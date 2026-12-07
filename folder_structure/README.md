# FolderStructure

Folder-to-Markdown Structure Generator (Production / Reusable Edition)

## Source

- App: FolderStructure
- Module: folder_to_md.py
- Support modules: FolderStructure_task.py

## Dependencies

- pyinstaller==6.14.2
- pyinstaller-hooks-contrib==2025.5
- PyQt5==5.15.11

## Entry

def run(self) -> TreeResult:
        """Validate input, scan the tree, and write the Markdown file if configured."""
        self._validate_root()

        self.logger.info(f"Target folder: {self.config.root_dir}")
        if self.config.exclude_dirs:
            self.logger.info(f"Excluding dirs:  {', '.join(sorted(self.config.exclude_dirs))}")
        if self.config.exclude_files:
            self.logger.info(f"Excluding files: {', '.join(sorted(self.config.exclude_files))}")
        if self.config.max_depth is not None:
            self.logger.info(f"Max depth: {self.config.max_depth}")
        if self.config.output_file is not None:
            self.logger.info(f"Output file: {self.config.output_file}")
        self.logger.info("-" * 60)
        self.logger.info("Scanning...\n")

        markdown = self.generate()

        self.logger.info("-" * 60)
        self.logger.info(f"Scan complete: {self.stats}")

        output_path = None
        if self.config.output_file is not None:
            output_path = self._write_output(markdown)

        return TreeResult(markdown=markdown, stats=self.stats, output_path=output_path)

    def generate(self) -> str:
        """Scan the tree and return the Markdown content as a string (no file I/O)."""
        self.stats = TreeStats()
        lines = self._build_tree(self.config.root_dir, indent=0, depth=0)
        return "\n".join(lines)

    # -- internals ----------------------------------------------------------- #

    def _validate_root(self) -> None:
        if not self.config.root_dir.exists()