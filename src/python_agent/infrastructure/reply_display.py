"""Render a completed model reply in the interactive terminal."""

from rich import box
from rich.console import Console
from rich.markdown import Markdown, TableElement
from rich.panel import Panel


class ReplyTable(TableElement):
    def __rich_console__(self, console, options):
        for table in super().__rich_console__(console, options):
            table.box = box.MINIMAL
            for column in table.columns:
                column.overflow = "fold"
            yield table


class ReplyMarkdown(Markdown):
    elements = {**Markdown.elements, "table_open": ReplyTable}


def print_reply(text: str) -> None:
    console = Console()
    console.print(Panel(
        ReplyMarkdown(text),
        box=box.ROUNDED,
        border_style="blue",
        padding=(0, 1),
        width=min(console.width, 100),
    ))
