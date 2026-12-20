"""Convert a successful C++ parser run to typed, compressed Parquet in bounded batches."""
import argparse
import json
from pathlib import Path
import shutil
import pyarrow as pa
import pyarrow.csv as csv
import pyarrow.parquet as pq

TEXT = {"venue", "symbol", "event", "side", "message_type"}
UNSIGNED = {"order_id", "seq", "size", "new_size", "bid_sz", "ask_sz",
            "executed_size", "channel", "session", "flags"}
COLUMNS = {
    "orders": "ts_exch_ns ts_capture_ns venue symbol event order_id side price size new_price new_size flags seq message_type executed_size execution_price ts_send_ns channel session".split(),
    "bbo": "ts_exch_ns ts_capture_ns venue symbol bid_px bid_sz ask_px ask_sz seq".split(),
    "admin": "ts_exch_ns ts_capture_ns venue symbol message_type flags seq".split(),
}

def convert_run(source, output):
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    partial = output.with_name(output.name + ".partial")
    partial.mkdir(parents=True, exist_ok=False)
    summary = json.loads((source / "summary.json").read_text())
    for table, columns in COLUMNS.items():
        types = {name: (pa.string() if name in TEXT else
                        pa.uint64() if name in UNSIGNED else pa.int64())
                 for name in columns}
        reader = csv.open_csv(
            source / f"SPY_{table}.csv",
            convert_options=csv.ConvertOptions(column_types=types,
                                               strings_can_be_null=True,
                                               null_values=[""]),
        )
        if reader.schema.names != columns:
            raise ValueError(f"Unexpected {table} schema: {reader.schema.names}")
        with pq.ParquetWriter(partial / f"SPY_{table}.parquet",
                              reader.schema, compression="zstd") as writer:
            for batch in reader:
                writer.write_batch(batch)
    shutil.copyfile(source / "summary.json", partial / "summary.json")
    partial.rename(output)
    print(f"Parquet output ready at {output}; {summary['order_events']} order events")

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_directory", type=Path)
    parser.add_argument("output_directory", type=Path)
    args = parser.parse_args()
    convert_run(args.input_directory, args.output_directory)

if __name__ == "__main__":
    main()
