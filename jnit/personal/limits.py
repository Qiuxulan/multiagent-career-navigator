"""Local material budgets, configurable in .env or the process environment."""
import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import dotenv_values


@dataclass(frozen=True)
class Limits:
    max_files: int = 100000
    total_mb: int = 2048
    file_mb: int = 100
    pdf_pages: int = 2000
    docx_mb: int = 128
    chunk_lines: int = 120
    chunk_chars: int = 4000
    long_line_chars: int = 32000
    search_hits: int = 32
    overview_hits: int = 32
    source_limit: int = 48
    per_file: int = 6
    evidence_chars: int = 80000
    project_names: int = 400
    file_examples: int = 500
    extra_queries: int = 4
    extra_hits: int = 12

    @classmethod
    def load(cls):
        root = Path(__file__).resolve().parents[2]
        values = {**dotenv_values(root.parent/'jnit2'/'.env'), **dotenv_values(root/'.env'), **os.environ}
        options = {}
        for name, default in cls.__dataclass_fields__.items():
            raw = values.get('JNIT_PERSONAL_'+name.upper())
            if raw is None:
                continue
            try:
                value = int(raw)
            except (ValueError, TypeError):
                raise ValueError('个人材料限制必须为整数：'+name) from None
            if value < 1:
                raise ValueError('个人材料限制必须为正整数：'+name)
            options[name] = value
        return cls(**options)
