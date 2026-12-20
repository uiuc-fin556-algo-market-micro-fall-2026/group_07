// FIN 556 DEEP+ starter. Wire formats are documented in docs/iex_data.md.
#include <zlib.h>
#include <algorithm>
#include <array>
#include <cstdint>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <vector>

namespace fs = std::filesystem;
using Bytes = std::vector<unsigned char>;
void require(bool ok, const std::string& message) {
    if (!ok) throw std::runtime_error(message);
}
uint64_t number(const unsigned char* p, size_t length, bool little = true) {
    uint64_t value = 0;
    for (size_t i = 0; i < length; ++i) {
        size_t index = little ? length - 1 - i : i;
        value = (value << 8) | p[index];
    }
    return value;
}
uint64_t field(const Bytes& b, size_t offset, size_t length, bool little = true) {
    require(offset <= b.size() && length <= b.size() - offset, "Truncated binary field");
    return number(b.data() + offset, length, little);
}
std::string symbol_at(const Bytes& b) {
    require(b.size() >= 18, "Truncated symbol");
    std::string symbol(b.begin() + 10, b.begin() + 18);
    while (!symbol.empty() && symbol.back() == ' ') symbol.pop_back();
    return symbol;
}
class Input {
    gzFile file_;
public:
    explicit Input(const std::string& path) : file_(gzopen(path.c_str(), "rb")) {
        require(file_ != nullptr, "Cannot open input capture");
    }
    ~Input() { gzclose(file_); }
    bool read(Bytes& b, size_t length, bool eof_ok = false) {
        b.resize(length);
        size_t offset = 0;
        while (offset < length) {
            int count = gzread(file_, b.data() + offset,
                               static_cast<unsigned>(length - offset));
            if (count < 0) throw std::runtime_error("gzip read error");
            if (count == 0) {
                int error = Z_OK;
                gzerror(file_, &error);
                require(error == Z_OK || error == Z_STREAM_END, "Corrupt gzip stream");
                if (offset == 0 && eof_ok) return false;
                throw std::runtime_error("Truncated capture");
            }
            offset += static_cast<size_t>(count);
        }
        return true;
    }
};
struct Order { char side; int64_t price; uint64_t size; };
struct Quote {
    std::optional<int64_t> bid, ask;
    uint64_t bid_size = 0, ask_size = 0;
    bool operator==(const Quote& q) const {
        return std::tie(bid, ask, bid_size, ask_size) ==
               std::tie(q.bid, q.ask, q.bid_size, q.ask_size);
    }
};
class Book {
    std::unordered_map<uint64_t, Order> orders_;
    std::map<int64_t, uint64_t> bids_, asks_;
public:
    Order get(uint64_t id) const {
        auto found = orders_.find(id);
        require(found != orders_.end(), "Unknown SPY order reference. Capture may start mid-session or have a gap.");
        return found->second;
    }
    void remove(uint64_t id) {
        Order old = get(id);
        auto& levels = old.side == 'B' ? bids_ : asks_;
        auto level = levels.find(old.price);
        require(level != levels.end() && level->second >= old.size, "Book size inconsistency");
        level->second -= old.size;
        if (level->second == 0) levels.erase(level);
        orders_.erase(id);
    }
    void add(uint64_t id, Order order) {
        require(orders_.count(id) == 0, "Duplicate order ID");
        require(order.size > 0 && order.price > 0, "Invalid order price or size");
        orders_.emplace(id, order);
        auto& levels = order.side == 'B' ? bids_ : asks_;
        levels[order.price] += order.size;
    }
    void clear() { orders_.clear(); bids_.clear(); asks_.clear(); }
    Quote quote() const {
        Quote q;
        if (!bids_.empty()) { q.bid = bids_.rbegin()->first; q.bid_size = bids_.rbegin()->second; }
        if (!asks_.empty()) { q.ask = asks_.begin()->first; q.ask_size = asks_.begin()->second; }
        return q;
    }
};
void optional_price(std::ostream& out, const std::optional<int64_t>& price) {
    if (price) out << *price;
}
class Decoder {
    Book book_;
    std::string symbol_;
    std::ofstream orders_, bbo_, admin_;
    std::optional<uint32_t> channel_, session_;
    std::optional<uint64_t> next_;
    bool started_ = false;
    bool ended_ = false;
    uint64_t selected_ = 0, duplicates_ = 0, messages_ = 0;
    std::map<char, uint64_t> types_;

    void message(const Bytes& b, uint64_t capture, uint64_t seq, uint64_t send) {
        require(b.size() >= 10, "Message shorter than common DEEP+ header");
        char type = static_cast<char>(b[0]);
        ++types_[type]; ++messages_;
        uint64_t timestamp = field(b, 2, 8);
        require(timestamp <= INT64_MAX, "Negative or invalid exchange timestamp");
        if (type == 'S') {
            if (b[1] == 'O') {
                require(!started_, "Second start of messages in one session");
                started_ = true;
            }
            if (b[1] == 'C') ended_ = true;
            return;
        }
        // Fail on new message types instead of risking an incomplete book.
        require(std::string("D H I O P E a M R L T B C").find(type) != std::string::npos &&
                type != ' ', "Unsupported DEEP+ message type");
        std::string symbol = symbol_at(b);
        if (symbol != symbol_) return;
        bool book_event = std::string("aMRLC").find(type) != std::string::npos;
        if (!book_event) {
            admin_ << timestamp << ',' << capture << ",IEX," << symbol << ','
                   << type << ',' << unsigned(b[1]) << ',' << seq << '\n';
            return;
        }
        require(started_, "Start-of-messages event missing. Use a complete session capture.");
        require(!ended_, "Order event after end of messages");
        size_t minimum = type == 'C' ? 18 : (type == 'R' ? 26 : (type == 'L' ? 46 : 38));
        require(b.size() >= minimum, "Truncated DEEP+ order message");
        Quote before = book_.quote();
        uint64_t id = type == 'C' ? 0 : field(b, 18, 8);
        std::optional<Order> old, now;
        std::optional<int64_t> execution_price;
        uint64_t executed = 0;
        std::string event;
        if (type == 'a') {
            require(b[1] == '8' || b[1] == '5', "Invalid Add Order side");
            now = Order{b[1] == '8' ? 'B' : 'S', static_cast<int64_t>(field(b, 30, 8)), field(b, 26, 4)};
            book_.add(id, *now);
            event = "add";
        } else if (type == 'C') {
            book_.clear();
            event = "clear";
        } else {
            old = book_.get(id);
            if (type == 'M') {
                now = Order{old->side, static_cast<int64_t>(field(b, 30, 8)), field(b, 26, 4)};
                require(now->price > 0 && now->size > 0, "Invalid modified order");
                book_.remove(id);
                book_.add(id, *now);
                event = "modify";
            } else if (type == 'R') {
                book_.remove(id);
                event = "delete";
            } else {
                executed = field(b, 26, 4);
                require(executed > 0 && executed <= old->size, "Execution exceeds remaining order size");
                execution_price = static_cast<int64_t>(field(b, 30, 8));
                require(*execution_price > 0, "Invalid execution price");
                book_.remove(id);
                if (executed < old->size) {
                    now = Order{old->side, old->price, old->size - executed};
                    book_.add(id, *now);
                }
                event = "execute";
            }
        }
        ++selected_;
        orders_ << timestamp << ',' << capture << ",IEX," << symbol_ << ',' << event << ',';
        if (type != 'C') orders_ << id;
        orders_ << ',';
        if (now) orders_ << now->side;
        else if (old) orders_ << old->side;
        orders_ << ',';
        if (old) orders_ << old->price;
        else if (now) orders_ << now->price;
        orders_ << ',';
        if (old) orders_ << old->size;
        else if (now) orders_ << now->size;
        orders_ << ',';
        if (now) orders_ << now->price;
        orders_ << ',' << (now ? now->size : 0) << ',' << unsigned(b[1]) << ',' << seq
                << ',' << type << ',' << executed << ',';
        optional_price(orders_, execution_price);
        orders_ << ',' << send << ',' << *channel_ << ',' << *session_ << '\n';
        Quote after = book_.quote();
        if (!(before == after)) {
            bbo_ << timestamp << ',' << capture << ",IEX," << symbol_ << ',';
            optional_price(bbo_, after.bid);
            bbo_ << ',' << after.bid_size << ',';
            optional_price(bbo_, after.ask);
            bbo_ << ',' << after.ask_size << ',' << seq << '\n';
        }
    }
public:
    Decoder(const fs::path& out, std::string symbol) : symbol_(std::move(symbol)),
        orders_(out / "SPY_orders.csv"), bbo_(out / "SPY_bbo.csv"), admin_(out / "SPY_admin.csv") {
        require(orders_.is_open() && bbo_.is_open() && admin_.is_open(), "Cannot open output files");
        orders_.exceptions(std::ios::badbit | std::ios::failbit);
        bbo_.exceptions(std::ios::badbit | std::ios::failbit);
        admin_.exceptions(std::ios::badbit | std::ios::failbit);
        orders_ << "ts_exch_ns,ts_capture_ns,venue,symbol,event,order_id,side,price,size,new_price,new_size,flags,seq,message_type,executed_size,execution_price,ts_send_ns,channel,session\n";
        bbo_ << "ts_exch_ns,ts_capture_ns,venue,symbol,bid_px,bid_sz,ask_px,ask_sz,seq\n";
        admin_ << "ts_exch_ns,ts_capture_ns,venue,symbol,message_type,flags,seq\n";
    }
    void packet(const Bytes& packet, uint64_t capture) {
        require(packet.size() >= 14, "Truncated Ethernet packet");
        size_t ip = 14;
        uint64_t ether_type = field(packet, 12, 2, false);
        while (ether_type == 0x8100 || ether_type == 0x88a8) {
            ether_type = field(packet, ip + 2, 2, false);
            ip += 4;
        }
        if (ether_type != 0x0800) {
            require(ether_type != 0x86dd, "IPv6 capture unsupported by this starter");
            return; // ARP and other non-IP frames.
        }
        require(packet.size() >= ip + 20, "Truncated IPv4 header");
        require((packet[ip] >> 4) == 4, "Invalid IPv4 version");
        size_t ihl = (packet[ip] & 15) * 4;
        size_t ip_length = field(packet, ip + 2, 2, false);
        require(ihl >= 20 && ip_length >= ihl && ip_length <= packet.size() - ip, "Invalid IPv4 length");
        require((field(packet, ip + 6, 2, false) & 0x3fff) == 0, "Fragmented IP capture unsupported");
        if (packet[ip + 9] != 17) return;
        size_t udp = ip + ihl;
        require(ip_length >= ihl + 8, "Truncated UDP header");
        size_t udp_length = field(packet, udp + 4, 2, false);
        require(udp_length >= 8 && udp_length <= ip_length - ihl, "Invalid UDP length");
        size_t tp = udp + 8;
        if (udp_length < 12 || field(packet, tp + 2, 2) != 0x8005) return;
        require(udp_length >= 48, "Truncated IEX-TP header");
        require(packet[tp] == 1, "Unsupported IEX-TP version");
        uint32_t channel = field(packet, tp + 4, 4);
        uint32_t session = field(packet, tp + 8, 4);
        if (!channel_) { channel_ = channel; session_ = session; }
        require(channel == channel_ && session == session_,
                "Multiple DEEP+ channels/sessions. Split the capture into one session/channel first.");
        size_t payload = field(packet, tp + 12, 2);
        size_t count = field(packet, tp + 14, 2);
        uint64_t first = field(packet, tp + 24, 8);
        uint64_t send = field(packet, tp + 32, 8);
        require(payload == udp_length - 48, "IEX-TP payload length mismatch");
        require(first <= UINT64_MAX - count, "Sequence overflow");
        size_t offset = tp + 40;
        size_t end = offset + payload;
        if (count > 0 && next_) require(first <= *next_, "IEX sequence gap detected");
        for (size_t i = 0; i < count; ++i) {
            require(offset + 2 <= end, "Missing message length");
            size_t length = field(packet, offset, 2);
            offset += 2;
            require(length > 0 && length <= end - offset, "Message length exceeds transport payload");
            uint64_t seq = first + i;
            if (next_ && seq < *next_) ++duplicates_;
            else {
                Bytes msg(packet.begin() + offset, packet.begin() + offset + length);
                message(msg, capture, seq, send);
                next_ = seq + 1;
            }
            offset += length;
        }
        require(offset == end, "Unexpected bytes after IEX message blocks");
    }
    void finish(const fs::path& out, uint64_t packets) {
        require(selected_ > 0, "No SPY order events decoded");
        orders_.close(); bbo_.close(); admin_.close();
        std::ofstream summary(out / "summary.json");
        summary.exceptions(std::ios::badbit | std::ios::failbit);
        summary << "{\n  \"symbol\": \"SPY\",\n  \"synthetic_status\": \"determined by input provenance, not inferred\",\n"
                << "  \"packets\": " << packets << ",\n  \"messages\": " << messages_
                << ",\n  \"order_events\": " << selected_ << ",\n  \"duplicate_messages\": " << duplicates_
                << ",\n  \"start_seen\": " << (started_ ? "true" : "false")
                << ",\n  \"end_seen\": " << (ended_ ? "true" : "false")
                << ",\n  \"message_counts\": {";
        bool first = true;
        for (const auto& [type, count] : types_) {
            if (!first) summary << ',';
            summary << "\n    \"" << type << "\": " << count;
            first = false;
        }
        summary << "\n  }\n}\n";
        summary.close();
        std::cout << "Decoded " << selected_ << " SPY order events from " << packets
                  << " packets. End-of-session seen: " << (ended_ ? "yes" : "no") << '\n';
    }
};
int main(int argc, char** argv) {
    fs::path temporary;
    try {
        require(argc == 3, "Usage: iex_parser INPUT.pcap[.gz] NEW_OUTPUT_DIRECTORY");
        fs::path output = argv[2];
        temporary = output.string() + ".partial";
        require(!fs::exists(output) && !fs::exists(temporary),
                "Output or .partial directory already exists. Choose a new output path.");
        Input input(argv[1]);
        Bytes header;
        input.read(header, 24);
        uint64_t magic = field(header, 0, 4);
        require(magic != 0x0a0d0d0a, "PCAPNG unsupported. Convert to classic PCAP first.");
        bool little = magic == 0xa1b2c3d4 || magic == 0xa1b23c4d;
        bool nanos = magic == 0xa1b23c4d || magic == 0x4d3cb2a1;
        require(little || magic == 0xd4c3b2a1 || magic == 0x4d3cb2a1, "Invalid PCAP magic");
        require(field(header, 4, 2, little) == 2 && field(header, 6, 2, little) == 4, "Unsupported PCAP version");
        require(field(header, 20, 4, little) == 1, "Only Ethernet PCAP link type 1 is supported");
        uint64_t snap = field(header, 16, 4, little);
        fs::create_directories(temporary);
        Decoder decoder(temporary, "SPY");
        uint64_t packets = 0;
        while (input.read(header, 16, true)) {
            uint64_t seconds = field(header, 0, 4, little);
            uint64_t fraction = field(header, 4, 4, little);
            uint64_t captured = field(header, 8, 4, little);
            uint64_t original = field(header, 12, 4, little);
            require(fraction < (nanos ? 1000000000ULL : 1000000ULL), "Invalid PCAP timestamp fraction");
            require(captured == original && captured <= snap && captured <= 16 * 1024 * 1024,
                    "Truncated or oversized PCAP packet");
            Bytes packet;
            input.read(packet, captured);
            decoder.packet(packet, seconds * 1000000000ULL + fraction * (nanos ? 1 : 1000));
            ++packets;
        }
        decoder.finish(temporary, packets);
        fs::rename(temporary, output);
    } catch (const std::exception& error) {
        std::cerr << "ERROR: " << error.what() << '\n';
        if (!temporary.empty() && fs::exists(temporary))
            std::cerr << "Incomplete output remains in " << temporary << ". Do not use it for research.\n";
        return 1;
    }
    return 0;
}
