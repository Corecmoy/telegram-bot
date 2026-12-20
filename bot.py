from pathlib import Path
_base = Path(__file__).resolve().parent
_code = "".join((_base / f"rin_part{i}.txt").read_text(encoding="utf-8") for i in (1, 2, 3))
exec(compile(_code, str(_base / "bot.py"), "exec"), globals())
