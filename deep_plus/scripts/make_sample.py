"""Generate artificial DEEP+ packets for local development. These are NOT market data."""
import argparse
from pathlib import Path
import struct

BASE_NS = 1_730_000_000_000_000_000

def system(code, timestamp=BASE_NS):
    return struct.pack("<ccq", b"S", code.encode(), timestamp)

def order(kind, order_id, size=0, price=0, flags=0, timestamp=BASE_NS, symbol="SPY"):
    message = struct.pack("<cBq8sq", kind.encode(), flags, timestamp,
                          symbol.encode().ljust(8, b" "), order_id)
    if kind in ("a", "M", "L"):
        message += struct.pack("<Iq", size, price)
    if kind == "L":
        message += struct.pack("<q", 999)
    return message

def clear(timestamp=BASE_NS):
    return struct.pack("<cBq8s", b"C", 0, timestamp, b"SPY     ")

def packet(messages, first_sequence, channel=1, session=1, vlan=False):
    blocks = b"".join(struct.pack("<H", len(m)) + m for m in messages)
    tp = struct.pack("<BBHIIHHqqq", 1, 0, 0x8005, channel, session,
                     len(blocks), len(messages), 0, first_sequence, BASE_NS)
    udp_length = 8 + len(tp) + len(blocks)
    udp = struct.pack("!HHHH", 1000, 10308, udp_length, 0) + tp + blocks
    ip = struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0,
                     64, 17, 0, b"\x01\x02\x03\x04", b"\xef\x01\x01\x01")
    ethernet = b"\0" * 12
    if vlan:
        ethernet += struct.pack("!HHH", 0x8100, 1, 0x0800)
    else:
        ethernet += struct.pack("!H", 0x0800)
    return ethernet + ip + udp

def capture(packets, endian="<", nanos=True):
    magic = 0xA1B23C4D if nanos else 0xA1B2C3D4
    result = struct.pack(endian + "IHHIIII", magic, 2, 4, 0, 0, 65535, 1)
    for index, frame in enumerate(packets):
        result += struct.pack(endian + "IIII", 1_730_000_000, index,
                              len(frame), len(frame)) + frame
    return result

def sample_messages():
    return [
        system("O"),
        order("a", 101, 100, 5_000_000, ord("8"), BASE_NS + 100),
        order("a", 102, 200, 5_000_100, ord("5"), BASE_NS + 200),
        order("M", 102, 150, 5_000_200, 1, BASE_NS + 300),
        # Execution price differs from booking price. The remaining order stays at its old price.
        order("L", 102, 50, 5_000_150, 0, BASE_NS + 400),
        order("R", 101, timestamp=BASE_NS + 500),
        clear(BASE_NS + 600),
        system("C", BASE_NS + 700),
    ]

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("xb") as out:
        out.write(capture([packet(sample_messages(), 1)]))
    print(f"Created SYNTHETIC capture at {args.output}")

if __name__ == "__main__":
    main()
