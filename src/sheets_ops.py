from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Iterator
import logging


import gspread


@dataclass
class Task:
    row_index: int
    id_value: str
    k: int
    prompt: str


class SheetRepo:
    def __init__(self, gspread_client: gspread.Client, sheet_id: str, worksheet_name: str, columns):
        self.gc = gspread_client
        self.sheet = self.gc.open_by_key(sheet_id)
        self.ws = self.sheet.worksheet(worksheet_name)

        self.id_col_name = columns.id
        self.prompt_prefix = columns.prompt_prefix
        self.image_prefix = columns.image_prefix
        self.prompt_count = int(columns.prompt_count)

        header = self.ws.row_values(1)
        self.col_map: Dict[str, int] = {name: idx + 1 for idx, name in enumerate(header)}

        required = [self.id_col_name]
        required += [f"{self.prompt_prefix}{i}" for i in range(1, self.prompt_count + 1)]
        required += [f"{self.image_prefix}{i}" for i in range(1, self.prompt_count + 1)]
        missing = [c for c in required if c not in self.col_map]
        if missing:
            raise ValueError(f"Sheet header missing columns: {missing}")
    def find_row_by_id(self, id_value: str) -> int | None:
        """Return the sheet row number (1-based) where the ID column equals id_value.

        Returns None if not found.
        """
        values = self.ws.get_all_values()
        if not values:
            return None

        id_idx = self.col_map[self.id_col_name] - 1  # 0-based index in returned rows
        target = str(id_value).strip()

        # values[0] is header row; data starts at row 2
        for row_no, row in enumerate(values[1:], start=2):
            if id_idx < len(row) and str(row[id_idx]).strip() == target:
                return row_no
        return None

    def iter_tasks(
        self,
        start_row: int,
        max_rows: int,
        stop_when_prompt1_empty: bool = False,
        stop_when_all_prompts_empty: bool = True,
    ) -> Iterator[Task]:
        values = self.ws.get_all_values()
        data_rows = values[start_row - 1:]
        if max_rows and max_rows > 0:
            data_rows = data_rows[:max_rows]

        prompt_cols = [f"{self.prompt_prefix}{k}" for k in range(1, self.prompt_count + 1)]

        for r_idx, row in enumerate(data_rows, start=start_row):
            # Early-stop rule: if Image_Prompt1 is empty and (optionally) all prompt columns are empty,
            # we assume there is no further work below this row.
            if stop_when_prompt1_empty:
                try:
                    p1 = row[self.col_map[prompt_cols[0]] - 1].strip()
                except Exception:
                    p1 = ""
                if not p1:
                    if stop_when_all_prompts_empty:
                        all_empty = True
                        for c in prompt_cols:
                            try:
                                v = row[self.col_map[c] - 1].strip()
                            except Exception:
                                v = ""
                            if v:
                                all_empty = False
                                break
                        if all_empty:
                            logging.info("Stop: all prompt columns are empty at row %s", r_idx)
                            break
                    else:
                        logging.info("Stop: %s is empty at row %s", prompt_cols[0], r_idx)
                        break
            id_val = row[self.col_map[self.id_col_name] - 1].strip()
            if not id_val:
                continue

            for k in range(1, self.prompt_count + 1):
                img_col = f"{self.image_prefix}{k}"
                prompt_col = f"{self.prompt_prefix}{k}"

                img_val = row[self.col_map[img_col] - 1].strip()
                if img_val:
                    continue  # 이미 채워져있으면 스킵

                prompt_val = row[self.col_map[prompt_col] - 1].strip()
                if not prompt_val:
                    continue  # 프롬프트가 비어있으면 스킵

                yield Task(row_index=r_idx, id_value=id_val, k=k, prompt=prompt_val)

    def update_image_link(self, row_index: int, k: int, link: str):
        col_name = f"{self.image_prefix}{k}"
        col_idx = self.col_map[col_name]
        self.ws.update_cell(row_index, col_idx, link)
