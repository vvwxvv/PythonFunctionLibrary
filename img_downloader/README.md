# ImgDownloaderApp

Parameters ---------- url_col : str | int Column that contains the image URL. Pass a string to match a header name (case-insensitive). Pass an int to use a fixed 0-based column index (headerless CSVs).

## Source

- Repo: https://github.com/vvwxvv/ImgDownloaderApp
- Module: img_downloader.py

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

def run(
        self,
        csv_path:   str | Path,
        output_dir: str | Path = "downloaded_images",
        has_header: bool       = True,
        encoding:   str        = "utf-8-sig",
    ) -> list[DownloadResult]:
        """
        Download all images listed in *csv_path*.

        Parameters
        ----------
        csv_path   : path to the CSV file
        output_dir : root folder for saving images and reports.
                     Images will be placed in a subfolder named
                     `<csv_stem>_download_imgs` under this directory.
                     Error reports are saved directly in this root.
        has_header : True = first row is a header; False = headerless CSV
        encoding   : file encoding (default handles BOM-prefixed UTF-8)

        Returns
        -------
        List of DownloadResult objects — one per data row.
        """
        csv_path = Path(csv_path)
        base_dir = Path(output_dir)
        base_dir.mkdir(parents=True, exist_ok=True)

        # 图片存放子目录：<csv文件名>_download_imgs
        image_dir = base_dir / f"{csv_path.stem}_download_imgs"
        image_dir.mkdir(parents=True, exist_ok=True)

        # ── 启动提示 ─────────────────────────────────────────────────────
        print(f"\n🚀 Starting download from {csv_path.name}", flush=True)
        print(f"📂 Images will be saved to: {image_dir.resolve()}", flush=True)
        print(f"⏱️  Timeout per request: {self.timeout}s", flush=True)
        print(f"⏳ Processing... (line numbers below)\n", flush=True)

        results: list[DownloadResult] = []

        with open(csv_path, newline="", encoding=encoding, errors="replace") as f:
            reader    = csv.reader(f)
            headers   = next(reader) if has_header else None
            col_map   = self._build_col_map(headers)

            url_idx   = self._resolve(self.url_col,  col_map, headers, "url_col")
            name_idxs = [
                self._resolve(c, col_map, headers, f"name_cols[{i}]")
                for i, c in enumerate(self.name_cols or [])
            ]

            for line_no, row in enumerate(reader, start=2 if has_header else 1)