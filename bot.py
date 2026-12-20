from pathlib import Path
_b = Path(__file__).resolve().parent
_code = "".join((_b / f"c{i:02d}.txt").read_text(encoding="utf-8") for i in range(12))
exec(compile(_code, str(_b / "bot.py"), "exec"), globals())
