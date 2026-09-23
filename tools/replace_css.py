from pathlib import Path

HTML_PATH = Path(r"C:\Users\User\cscaapp\exam-ace\app\web\index.html")

NEW_CSS = """
  :root {
    --bg: #F7F8FC;
    --card: #FFFFFF;
    --ink: #111827;
    --muted: #667085;
    --line: #E6E8EF;
    --accent: #4F6EF7;
    --accent-hover: #4058D6;
    --navy: #172554;
    --lavender: #8B7CF6;
    --lavender-light: #F0EEFF;
    --weak: #D64545;
    --weak-bg: #FDEEEE;
    --developing: #B45309;
    --developing-bg: #FEF3C7;
    --strong: #059669;
    --strong-bg: #EAF7EF;
    --unknown: #8B8F98;
    --shadow-sm: 0 1px 2px rgba(16, 24, 40, 0.04);
    --shadow-md: 0 4px 12px rgba(16, 24, 40, 0.06);
    --shadow-lg: 0 12px 32px rgba(23, 37, 84, 0.12);
    --radius-sm: 10px;
    --radius: 14px;
    --radius-lg: 20px;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html { scroll-behavior: smooth; }
  body {
    margin: 0;
    font: 16px/1.5 "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--ink);
    padding-bottom: 110px;
  }
  header {
    position: sticky; top: 0; z-index: 5;
    background: rgba(247, 248, 252, 0.85);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--line);
    padding: 14px 20px; display: flex; align-items: center; justify-content: space-between;
  }
  header h1 { font-size: 18px; margin: 0; font-weight: 800; letter-spacing: -0.02em; color: var(--navy); }
  header .days { font-size: 13px; color: var(--muted); font-weight: 500; }
  main { max-width: 640px; margin: 0 auto; padding: 24px 20px; }
  .card {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-lg);
    padding: 22px; margin-bottom: 16px;
    box-shadow: var(--shadow-sm);
  }
  .card:hover { box-shadow: var(--shadow-md); }
  .card h2 { font-size: 17px; margin: 0 0 10px; font-weight: 700; letter-spacing: -0.01em; color: var(--navy); }
  .card p { margin: 8px 0; }
  .muted { color: var(--muted); font-size: 13px; line-height: 1.5; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .big { font-size: 34px; font-weight: 800; letter-spacing: -0.03em; line-height: 1; }
  .pill {
    display: inline-flex; align-items: center; padding: 4px 10px; border-radius: 999px;
    font-size: 11.5px; font-weight: 600; color: var(--ink); background: var(--unknown);
    white-space: nowrap;
  }
  .pill.weak { background: var(--weak-bg); color: var(--weak); }
  .pill.developing { background: var(--developing-bg); color: var(--developing); }
  .pill.strong { background: var(--strong-bg); color: var(--strong); }
  .pill.premium { background: var(--navy); color: #fff; }
  .pill.free { background: var(--lavender-light); color: var(--navy); border: 1px solid #D9D4FF; }
  .block.locked { opacity: .6; }
  .note-error { color: var(--weak); }
  .note-ok { color: var(--strong); }
  #net-banner {
    display: none; position: sticky; top: 60px; z-index: 4;
    background: var(--developing-bg); border-bottom: 1px solid #F2DFA6;
    padding: 10px 20px; font-size: 13px; color: var(--developing);
  }
  #net-banner.show { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  #net-banner span { flex: 1; }
  #net-banner button {
    width: auto; margin: 0; padding: 6px 12px; font-size: 13px;
    background: #fff; border-color: #F2DFA6; color: var(--developing); text-align: center;
  }
  button {
    font: inherit; border: 1px solid var(--line); background: var(--card);
    color: var(--ink); border-radius: 12px; padding: 12px 14px; width: 100%;
    text-align: left; margin-bottom: 8px; cursor: pointer;
  }
  button.selected { border-color: var(--accent); background: #eef3ff; }
  button.correct { border-color: var(--strong); background: #eaf7ef; }
  button.wrong { border-color: var(--weak); background: #fdeeee; }
  button.primary {
    background: var(--accent); border-color: var(--accent); color: #fff;
    text-align: center; font-weight: 600;
  }
  button.ghost { text-align: center; color: var(--muted); }
  button:disabled { opacity: .55; }
  .bar { height: 6px; background: var(--line); border-radius: 999px; overflow: hidden; margin: 10px 0 14px; }
  .bar > i { display: block; height: 100%; background: var(--accent); width: 0; transition: width .2s; }
  .block { border-top: 1px solid var(--line); padding-top: 10px; margin-top: 10px; }
  .block:first-of-type { border-top: 0; margin-top: 0; padding-top: 0; }
  .block.done { opacity: .55; }
  .block .meta { font-size: 13px; color: var(--muted); }
  .qtext { font-size: 18px; font-weight: 600; margin: 4px 0 14px; }
  .label { font-size: 12px; text-transform: uppercase; letter-spacing: .04em; color: var(--muted); margin-top: 12px; }
  .timer { font-variant-numeric: tabular-nums; font-weight: 700; }
  .timer.warn { color: var(--weak); }
  .jump { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .jump .cell {
    width: 34px; height: 34px; padding: 0; margin: 0; border-radius: 9px;
    font-size: 13px; text-align: center; color: var(--muted);
  }
  .jump .cell.answered { border-color: var(--accent); color: var(--accent); background: #eef3ff; }
  .jump .cell.current { border-color: var(--accent); background: var(--accent); color: #fff; font-weight: 700; }
  .footer-actions {
    position: fixed; bottom: 0; left: 0; right: 0; background: var(--bg);
    backdrop-filter: blur(12px); border-top: 1px solid var(--line);
    padding: 10px 16px calc(10px + env(safe-area-inset-bottom));
  }
  .footer-actions > div { max-width: 560px; margin: 0 auto; }
  .hidden { display: none !important; }
  .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .chip {
    width: auto; margin: 0; padding: 8px 12px; border-radius: 999px;
    font-size: 13px; text-align: center; color: var(--muted);
  }
  .chip.on { border-color: var(--accent); background: var(--accent); color: #fff; font-weight: 600; }
  td .chip { margin-bottom: 0; }
  .spark { display: flex; align-items: flex-end; gap: 4px; height: 58px; margin: 12px 0 4px; }
  .spark > i { flex: 1; background: var(--accent); opacity: .3; border-radius: 4px 4px 0 0; }
  .spark > i.now { opacity: 1; }
  .spark-axis { display: flex; gap: 4px; font-size: 11px; color: var(--muted); }
  .spark-axis > span { flex: 1; text-align: center; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  td { padding: 7px 0; border-bottom: 1px solid var(--line); }
  td:last-child { text-align: right; }
  ul { padding-left: 18px; margin: 6px 0; }
"""


def main():
    html = HTML_PATH.read_text(encoding="utf-8")

    start = html.find(".note-ok { color: var(--strong); }")
    if start < 0:
        raise RuntimeError("Could not find CSS start marker")
    start += len(".note-ok { color: var(--strong); }")

    end = html.find("</style>", start)
    if end < 0:
        raise RuntimeError("Could not find CSS end marker")
    end += len("</style>")

    new_html = html[:start] + NEW_CSS + html[end:]
    HTML_PATH.write_text(new_html, encoding="utf-8")

    print("CSS replacement complete!")
    print(f"Replaced {end - start} characters of old CSS")


if __name__ == "__main__":
    main()
