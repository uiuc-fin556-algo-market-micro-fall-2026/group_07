# IEX Data and Parser Compatibility

## Obtain a real sample

Use IEX's resource page for the DEEP+ and transport specifications matching your capture. Check its sample links. If sample links or HIST downloads fail, request the course's archived capture. No real IEX files are bundled here.

On November 18, 2026, HIST reported direct historical downloads unavailable. The checked December 6, 2024 sample URL returned HTTP 404. Public listings alone do not establish availability. Real data collection is open.

## Wire-layout basis

The implementation was checked against DEEP+ v1.06, updated October 2026, and IEX-TP v1. It reads protocol ID 0x8005, 40-byte transport headers, two-byte message lengths, and a/M/R/L/C book messages. It accepts tail extensions and preserves raw flags.

Modify messages describe new total displayed size. Deletes and modifies may result from user or system action. Executions decrement remaining quantity. Clear messages remove all displayed orders for that symbol.

The revision history records a change to Add Order's type byte in September 2024. Check very early 1.0 captures explicitly rather than assuming compatibility.

This implementation is independent. Attribute any course or previous-student code added later.

## Supported input and limits

The starter supports one complete single-channel/session classic PCAP or gzip PCAP, Ethernet with VLAN tags, IPv4 and UDP. Both PCAP byte orders and microsecond/nanosecond timestamp storage are supported. Repeated/overlapping messages are deduplicated. Forward sequence gaps stop parsing.

PCAPNG, IPv6, fragmented IP, multi-channel merging, snapshots, TCP recovery, and network gap recovery need extensions. Unsupported layouts report errors. Other feed IDs and unrelated non-UDP traffic are skipped.

Start of Messages is required before SPY order updates. An arbitrary excerpt cannot reconstruct an already-populated book. Use a full session or implement snapshot recovery. End-of-session status is recorded so a prefix is not mistaken for a full day.

Packet checksums are not validated. Real-file completeness, timestamp accuracy and independent quote agreement still need verification.

## Sources

- [Specifications and samples](https://www.iex.io/resources/trading/market-data)
- [DEEP+ specification](https://www.iex.io/documents/iex-deep-plus-specification)
- [Transport specification](https://www.iex.io/documents/iex-tp-v1)
- [HIST download status](https://iextrading.com/trading/market-data/)
- [Historical data terms](https://www.iex.io/legal/hist-data-terms)

Record permissions and attribution. Specifications and raw data are not redistributed in this starter.
