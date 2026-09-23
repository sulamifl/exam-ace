from pathlib import Path

p = Path(r"C:\Users\User\cscaapp\exam-ace\app\web\index.html")
text = p.read_text(encoding="utf-8")

start = text.index("<style>")
end = text.index("</style>", start) + len("</style>")

new_css = """<style>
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
    transition: box-shadow 0.2s ease, transform 0.2s ease;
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
    color: var(--ink); border-radius: var(--radius); padding: 13px 16px; width: 100%;
    text-align: left; margin-bottom: 8px; cursor: pointer;
  }
  button:hover:not(:disabled) { border-color: var(--accent); background: var(--lavender-light); }
  button.selected { border-color: var(--accent); background: var(--lavender-light); color: var(--navy); }
  button.correct { border-color: var(--strong); background: var(--strong-bg); color: var(--strong); }
  button.wrong { border-color: var(--weak); background: var(--weak-bg); color: var(--weak); }
  button.primary {
    background: var(--accent); border-color: var(--accent); color: #fff;
    text-align: center; font-weight: 600;
  }