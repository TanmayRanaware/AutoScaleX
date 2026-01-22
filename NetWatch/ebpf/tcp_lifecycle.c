/*
 * NetWatch: TCP Connection Lifecycle Tracing
 * 
 * This eBPF program traces TCP connection lifecycle events:
 * - Connection start (socket creation)
 * - SYN sent
 * - SYN-ACK received
 * - Connection established
 * - Connection close
 * 
 * Design decisions:
 * - Use kprobes for maximum kernel compatibility
 * - Ring buffers for zero-copy event streaming
 * - Minimal map lookups to reduce overhead
 * - Per-CPU maps to avoid contention
 */

#include <uapi/linux/bpf.h>
#include <uapi/linux/ptrace.h>
#include <linux/socket.h>
#include <linux/net.h>
#include <linux/in.h>
#include <linux/inet.h>
#include <linux/tcp.h>
#include <linux/skbuff.h>
#include <linux/ip.h>
#include <linux/ipv6.h>
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>

#define MAX_NODES 256
#define CONNECTION_TIMEOUT_NS 60000000000ULL  // 60 seconds

// Event types
enum event_type {
    CONN_START = 1,
    CONN_SYN_SENT,
    CONN_SYN_RECV,
    CONN_ESTABLISHED,
    CONN_CLOSE
};

// Connection information structure
struct connection_info {
    __u32 src_ip;
    __u32 dst_ip;
    __u16 src_port;
    __u16 dst_port;
    __u64 start_time_ns;
    __u64 syn_sent_time_ns;
    __u64 syn_recv_time_ns;
    __u64 established_time_ns;
    __u32 seq;
    __u32 ack;
};

// Event structure sent to userspace
struct tcp_event {
    __u32 event_type;
    __u64 timestamp_ns;
    __u32 connection_id_hash;  // Hash of 5-tuple
    __u32 src_ip;
    __u32 dst_ip;
    __u16 src_port;
    __u16 dst_port;
    __u32 seq;
    __u32 ack;
    __u32 rtt_us;  // RTT estimate in microseconds
    __u8 node_id;
};

// Per-CPU ring buffer for events
struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1024 * 1024);  // 1MB ring buffer
} events SEC(".maps");

// Map to track active connections
struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 100000);
    __type(key, __u32);  // connection_id_hash
    __type(value, struct connection_info);
} connections SEC(".maps");

// Helper function to hash 5-tuple
static __always_inline __u32 hash_5tuple(__u32 src_ip, __u32 dst_ip, 
                                         __u16 src_port, __u16 dst_port) {
    __u32 hash = 0;
    hash ^= src_ip;
    hash ^= dst_ip;
    hash ^= (__u32)src_port << 16;
    hash ^= (__u32)dst_port;
    return hash;
}

// Helper function to get current timestamp
static __always_inline __u64 get_timestamp_ns(void) {
    return bpf_ktime_get_ns();
}

// Helper function to emit event
static __always_inline void emit_event(__u32 event_type, 
                                       struct connection_info *conn,
                                       __u32 seq, __u32 ack, __u32 rtt_us) {
    struct tcp_event *event = bpf_ringbuf_reserve(&events, sizeof(*event), 0);
    if (!event) {
        return;  // Ring buffer full, drop event
    }
    
    event->event_type = event_type;
    event->timestamp_ns = get_timestamp_ns();
    event->connection_id_hash = hash_5tuple(conn->src_ip, conn->dst_ip,
                                            conn->src_port, conn->dst_port);
    event->src_ip = conn->src_ip;
    event->dst_ip = conn->dst_ip;
    event->src_port = conn->src_port;
    event->dst_port = conn->dst_port;
    event->seq = seq;
    event->ack = ack;
    event->rtt_us = rtt_us;
    event->node_id = 0;  // Set by userspace
    
    bpf_ringbuf_submit(event, 0);
}

// Trace tcp_v4_connect - connection initiation
SEC("kprobe/tcp_v4_connect")
int BPF_KPROBE(tcp_v4_connect, struct sock *sk) {
    struct connection_info conn = {};
    __u64 ts = get_timestamp_ns();
    
    // Read socket information
    struct inet_sock *inet = (struct inet_sock *)sk;
    conn.src_ip = BPF_CORE_READ(inet, inet_saddr);
    conn.dst_ip = BPF_CORE_READ(inet, inet_daddr);
    conn.src_port = BPF_CORE_READ(inet, inet_sport);
    conn.dst_port = BPF_CORE_READ(inet, inet_dport);
    
    // Normalize ports (network byte order)
    conn.src_port = __builtin_bswap16(conn.src_port);
    conn.dst_port = __builtin_bswap16(conn.dst_port);
    
    conn.start_time_ns = ts;
    
    __u32 conn_id = hash_5tuple(conn.src_ip, conn.dst_ip, 
                                conn.src_port, conn.dst_port);
    
    // Store connection info
    bpf_map_update_elem(&connections, &conn_id, &conn, BPF_ANY);
    
    // Emit CONN_START event
    emit_event(CONN_START, &conn, 0, 0, 0);
    
    return 0;
}

// Trace tcp_connect - SYN sent
SEC("kprobe/tcp_connect")
int BPF_KPROBE(tcp_connect, struct sock *sk) {
    struct inet_sock *inet = (struct inet_sock *)sk;
    __u32 src_ip = BPF_CORE_READ(inet, inet_saddr);
    __u32 dst_ip = BPF_CORE_READ(inet, inet_daddr);
    __u16 src_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_sport));
    __u16 dst_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_dport));
    
    __u32 conn_id = hash_5tuple(src_ip, dst_ip, src_port, dst_port);
    
    struct connection_info *conn = bpf_map_lookup_elem(&connections, &conn_id);
    if (!conn) {
        return 0;
    }
    
    conn->syn_sent_time_ns = get_timestamp_ns();
    
    // Read sequence number from TCP control block
    struct tcp_sock *tp = (struct tcp_sock *)sk;
    __u32 seq = BPF_CORE_READ(tp, write_seq);
    conn->seq = seq;
    
    bpf_map_update_elem(&connections, &conn_id, conn, BPF_ANY);
    
    // Emit CONN_SYN_SENT event
    emit_event(CONN_SYN_SENT, conn, seq, 0, 0);
    
    return 0;
}

// Trace tcp_finish_connect - connection established
SEC("kprobe/tcp_finish_connect")
int BPF_KPROBE(tcp_finish_connect, struct sock *sk) {
    struct inet_sock *inet = (struct inet_sock *)sk;
    __u32 src_ip = BPF_CORE_READ(inet, inet_saddr);
    __u32 dst_ip = BPF_CORE_READ(inet, inet_daddr);
    __u16 src_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_sport));
    __u16 dst_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_dport));
    
    __u32 conn_id = hash_5tuple(src_ip, dst_ip, src_port, dst_port);
    
    struct connection_info *conn = bpf_map_lookup_elem(&connections, &conn_id);
    if (!conn) {
        return 0;
    }
    
    __u64 now = get_timestamp_ns();
    conn->established_time_ns = now;
    
    // Calculate RTT estimate (time from SYN sent to established)
    __u32 rtt_us = 0;
    if (conn->syn_sent_time_ns > 0) {
        rtt_us = (now - conn->syn_sent_time_ns) / 1000;
    }
    
    struct tcp_sock *tp = (struct tcp_sock *)sk;
    __u32 seq = BPF_CORE_READ(tp, snd_nxt);
    __u32 ack = BPF_CORE_READ(tp, rcv_nxt);
    conn->seq = seq;
    conn->ack = ack;
    
    bpf_map_update_elem(&connections, &conn_id, conn, BPF_ANY);
    
    // Emit CONN_ESTABLISHED event
    emit_event(CONN_ESTABLISHED, conn, seq, ack, rtt_us);
    
    return 0;
}

// Trace tcp_close - connection close
SEC("kprobe/tcp_close")
int BPF_KPROBE(tcp_close, struct sock *sk) {
    struct inet_sock *inet = (struct inet_sock *)sk;
    __u32 src_ip = BPF_CORE_READ(inet, inet_saddr);
    __u32 dst_ip = BPF_CORE_READ(inet, inet_daddr);
    __u16 src_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_sport));
    __u16 dst_port = __builtin_bswap16(BPF_CORE_READ(inet, inet_dport));
    
    __u32 conn_id = hash_5tuple(src_ip, dst_ip, src_port, dst_port);
    
    struct connection_info *conn = bpf_map_lookup_elem(&connections, &conn_id);
    if (!conn) {
        return 0;
    }
    
    // Emit CONN_CLOSE event
    __u32 rtt_us = 0;
    if (conn->established_time_ns > 0 && conn->syn_sent_time_ns > 0) {
        rtt_us = (conn->established_time_ns - conn->syn_sent_time_ns) / 1000;
    }
    emit_event(CONN_CLOSE, conn, conn->seq, conn->ack, rtt_us);
    
    // Clean up connection from map
    bpf_map_delete_elem(&connections, &conn_id);
    
    return 0;
}

char _license[] SEC("license") = "GPL";
