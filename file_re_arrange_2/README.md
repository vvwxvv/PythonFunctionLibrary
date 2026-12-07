# FileReArrangeApp

fc_engines.py ------------- The two processing engines:

## Source

- App: FileReArrangeApp
- Module: file_collector_engines.py
- Support modules: classify_file_types.py, create_csv_log.py, file_connector.py, fs_utils.py, get_logger.py, taxonomy.py

## Dependencies

- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5
- PyQt5==5.15.11

## Entry

def run(self) -> CollectionReport:
        report = CollectionReport(config=self.cfg)
        self._validate()
        self._prepare_dest()

        matched = self._scan()
        self.log.info("Found %d matching file(s) under %s", len(matched), self.cfg.source_dir)

        for src in matched:
            report.results.append(self._process(src))

        report.finished = _now()
        self.log.info(report.summary())
        return report

    # ── private ─────────────────────────────────────────────────────────── #

    def _validate(self) -> None:
        _assert_source(self.cfg.source_dir)

    def _prepare_dest(self) -> None:
        if self.cfg.dry_run:
            self.log.info("[DRY RUN] Would create: %s", self.cfg.dest_dir)
            return
        self.cfg.dest_dir.mkdir(parents=True, exist_ok=True)

    def _scan(self) -> List[Path]:
        exts = {f".{e}" for e in self.cfg.formats}
        glob = "**/*" if self.cfg.recursive else "*"
        return sorted(
            p for p in self.cfg.source_dir.glob(glob)
            if p.is_file() and p.suffix.lower() in exts
        )

    def _process(self, src: Path) -> FileResult:
        size = src.stat().st_size

        if self.cfg.dry_run:
            self.log.info("[DRY RUN] Would copy: %s", src.name)
            return FileResult(source=src, destination=None,
                              category="manual", status="dry_run",
                              size_bytes=size)

        dest = resolve_dest(src, self.cfg.dest_dir, self.cfg.on_conflict)

        if dest is None:
            self.log.info("Skipped (exists)