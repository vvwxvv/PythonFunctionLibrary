# CSVPrefixApp

csv_prefix_tool.py — headless CSV column-prefix + export utility.

## Source

- Repo: https://github.com/vvwxvv/CSVPrefixApp
- Module: csv_prefix.py

## Dependencies

- altgraph==0.17.4
- packaging==25.0
- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5
- PyQt5==5.15.11
- PyQt5-Qt5==5.15.2
- PyQt5_sip==12.17.0
- python-dotenv==1.1.1
- pywin32-ctypes==0.2.3
- scipy==1.17.1
- vtracer==0.6.15

## Entry

def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)

    try:
        if args.list_headers:
            headers, _ = read_csv(args.input_csv)
            print("Headers: " + ", ".join(headers))
            return 0

        if not args.prefix:
            raise CsvToolError("No prefix given. Use --prefix https://www/xx/")

        result = process_csv(
            args.input_csv,
            prefix=args.prefix,
            columns=_split_columns(args.columns),
            all_columns=args.all_columns,
            output=args.output,
            output_dir=args.output_dir,
            dry_run=args.dry_run,
        )

        print(f"Rows: {result['row_count']}")
        print(f"Prefix: {args.prefix}")
        print(f"Header(s)