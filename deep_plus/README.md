# DEEP+ input adapter

Run from this directory with a C++17 compiler, zlib and the root Python environment.

    make test
    make demo
    python scripts/to_parquet.py data/parsed/iex/synthetic-demo data/parsed/iex/demo-parquet

Use new output directories on each run. The synthetic fixture checks message parsing, order lifecycles and the shared BBO schema. Do not mix it with the historical sample. For a licensed DEEP+ file, run build/iex_parser INPUT.pcap.gz NEW_CSV_DIR and convert the CSV directory into an empty iex/YYYYMMDD folder in a separate parsed root. Independently verify real coverage and book reconstruction before using it in research. The empirical DEEP price-level parser is scripts/iex_deep_extract.py in the repository root.
