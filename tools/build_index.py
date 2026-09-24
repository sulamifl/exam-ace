# -*- coding: utf-8 -*-
"""Full build and update for app/web/index.html.
Applies:
1. Unified visual design system (CSS tokens, dark UI).
2. Global header navigation (desktop & mobile tab bar).
3. Section 4 Landing page redesign (balanced 2-column hero, interactive preview, syllabus preview, transparent pricing).
4. Section 5 Independent Topic Practice (syllabus modules, skill selection filter, quick practice, repeat practice).
5. Dark theme fixes across all feedback and summary screens.
"""

from pathlib import Path

INDEX_PATH = Path(r"c:\Users\User\cscaapp\exam-ace\app\web\index.html")

def build():
    with open(INDEX_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    # 1. Replace <style>...</style> block
    style_start = content.index("<style>")
    style_end = content.index("</style>", style_start) + len("</style>")

    new_css = """<style>
  :root {
    --bg: #0B1020;
    --surface: #111827;
    --surface-raised: #151D2E;
    --card: #111827;
    --card-hover: #151D2E;
    --card-elevated: #151D2E;
    --ink: #FFFFFF;
    --muted: #A3AAB8;
    --line: #273044;
    --line-light: #374151;
    --accent: #6366F1;
    --accent-hover: #4F46E5;
    --accent-soft: rgba(99, 102, 241, 0.15);
    --secondary-accent: #8B5CF6;
    --success: #22C55E;
    --success-bg: rgba(34, 197, 94, 0.12);
    --success-border: rgba(34, 197, 94, 0.35);
    --warning: #F59E0B;
    --warning-bg: rgba(245, 158, 11, 0.12);
    --warning-border: rgba(245, 158, 11, 0.35);
    --error: #EF4444;
    --error-bg: rgba(239, 68, 68, 0.12);
    --error-border: rgba(239, 68, 68, 0.35);
    --weak: #EF4444;
    --weak-bg: rgba(239, 68, 68, 0.12);
    --developing: #F59E0B;
    --developing-bg: rgba(245, 158, 11, 0.12);
    --strong: #22C55E;
    --strong-bg: rgba(34, 197, 94, 0.12);
    --unknown: #64748B;
    --shadow-sm: 0 2px 4px 0 rgba(0, 0, 0, 0.3);
    --shadow-md: 0 8px 16px -2px rgba(0, 0, 0, 0.4);
    --shadow-lg: 0 16px 24px -4px rgba(0, 0, 0, 0.5);
    --radius-sm: 8px;
    --radius: 12px;
    --radius-lg: 16px;
  }
  * { box-sizing: border-box; -webkit-tap-highlight-color: transparent; }
  html { scroll-behavior: smooth; color-scheme: dark; }
  body {
    margin: 0;
    font: 15px/1.5 "Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    background: var(--bg);
    color: var(--ink);
    padding-bottom: 110px;
    -webkit-font-smoothing: antialiased;
  }
  
  /* Persistent Global Header */
  #mainHeader {
    position: sticky; top: 0; z-index: 40;
    background: rgba(11, 16, 32, 0.92);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--line);
    padding: 12px 24px; display: flex; align-items: center; justify-content: space-between;
  }
  .header-left { display: flex; align-items: center; gap: 24px; }
  .header-right { display: flex; align-items: center; gap: 10px; }
  .brand {
    font-size: 18px; font-weight: 800; letter-spacing: -0.025em; color: var(--ink);
    text-decoration: none; display: flex; align-items: center; gap: 8px; cursor: pointer;
  }
  .brand-badge {
    font-size: 10.5px; font-weight: 700; background: rgba(99, 102, 241, 0.2);
    color: #A5B4FC; padding: 2px 7px; border-radius: 999px; border: 1px solid rgba(99, 102, 241, 0.3);
  }
  .nav-links { display: flex; align-items: center; gap: 6px; }
  .nav-item {
    font-size: 13.5px; font-weight: 500; color: var(--muted); padding: 6px 12px;
    border-radius: var(--radius-sm); text-decoration: none; cursor: pointer;
    transition: all 0.15s ease;
  }
  .nav-item:hover { color: var(--ink); background: rgba(255, 255, 255, 0.05); }
  .nav-item.active { color: #FFFFFF; background: rgba(99, 102, 241, 0.2); font-weight: 600; }
  header .days {
    font-size: 12.5px; font-weight: 600; color: #818CF8;
    background: rgba(99, 102, 241, 0.18); border: 1px solid rgba(99, 102, 241, 0.3);
    padding: 4px 10px; border-radius: 999px; white-space: nowrap;
  }

  /* Mobile bottom tab navigation */
  .mobile-nav {
    display: none;
    position: fixed; bottom: 0; left: 0; right: 0; z-index: 35;
    background: rgba(11, 16, 32, 0.95);
    backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px);
    border-top: 1px solid var(--line);
    padding: 6px 12px calc(6px + env(safe-area-inset-bottom));
  }
  @media (max-width: 768px) {
    .mobile-nav.active {
      display: flex; align-items: center; justify-content: space-around;
    }
    body.has-mobile-nav {
      padding-bottom: 130px;
    }
    #mainHeader .nav-links { display: none; }
  }
  .mobile-nav-btn {
    display: flex; flex-direction: column; align-items: center; justify-content: center;
    gap: 3px; background: transparent; border: none; padding: 6px 10px; margin: 0;
    font-size: 11px; font-weight: 500; color: var(--muted); cursor: pointer; width: auto;
  }
  .mobile-nav-btn:hover { background: transparent; color: var(--ink); }
  .mobile-nav-btn.active { color: #818CF8; font-weight: 700; }
  .mobile-nav-icon { font-size: 18px; line-height: 1; }

  /* Main Container */
  main { max-width: 1160px; margin: 0 auto; padding: 24px 28px; }
  @media (max-width: 600px) { main { padding: 16px 16px; } }
  .app-inner { max-width: 740px; margin: 0 auto; }

  /* Cards & Shared Components */
  .card {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-lg);
    padding: 22px; margin-bottom: 16px;
    box-shadow: var(--shadow-sm);
    transition: border-color 0.2s ease, box-shadow 0.2s ease;
  }
  .card:hover { border-color: var(--line-light); box-shadow: var(--shadow-md); }
  .card h2 { font-size: 18px; margin: 0 0 10px; font-weight: 700; letter-spacing: -0.015em; color: var(--ink); }
  .card p { margin: 8px 0; color: #CBD5E1; font-size: 14.5px; }
  .muted { color: var(--muted); font-size: 13px; line-height: 1.5; }
  .row { display: flex; justify-content: space-between; align-items: center; gap: 12px; }
  .big { font-size: 32px; font-weight: 800; letter-spacing: -0.03em; line-height: 1; color: var(--ink); }
  .pill {
    display: inline-flex; align-items: center; padding: 3px 10px; border-radius: 999px;
    font-size: 12px; font-weight: 600; color: var(--ink); background: #1E293B;
    white-space: nowrap; border: 1px solid #334155;
  }
  .pill.weak { background: var(--weak-bg); color: #F87171; border-color: rgba(239, 68, 68, 0.3); }
  .pill.developing { background: var(--developing-bg); color: #FBBF24; border-color: rgba(245, 158, 11, 0.3); }
  .pill.strong { background: var(--strong-bg); color: #34D399; border-color: rgba(16, 185, 129, 0.3); }
  .pill.premium { background: var(--secondary-accent); color: #FFFFFF; border-color: var(--secondary-accent); }
  .pill.free { background: rgba(99, 102, 241, 0.18); color: #A5B4FC; border: 1px solid rgba(99, 102, 241, 0.35); }
  .block.locked { opacity: .6; }
  .note-error { color: #F87171; font-weight: 500; }
  .note-ok { color: #34D399; font-weight: 500; }
  
  /* Feedback cards in pure unified dark system */
  .feedback-card-correct {
    background: rgba(34, 197, 94, 0.08) !important;
    border: 1px solid rgba(34, 197, 94, 0.35) !important;
    color: var(--ink) !important;
  }
  .feedback-card-wrong {
    background: rgba(239, 68, 68, 0.08) !important;
    border: 1px solid rgba(239, 68, 68, 0.35) !important;
    color: var(--ink) !important;
  }
  .feedback-card-warning {
    background: rgba(245, 158, 11, 0.08) !important;
    border: 1px solid rgba(245, 158, 11, 0.35) !important;
    color: var(--ink) !important;
  }

  #net-banner {
    display: none; position: sticky; top: 57px; z-index: 9;
    background: var(--developing-bg); border-bottom: 1px solid rgba(245, 158, 11, 0.4);
    padding: 10px 20px; font-size: 13px; color: #FBBF24; font-weight: 500;
  }
  #net-banner.show { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
  #net-banner span { flex: 1; }
  #net-banner button {
    width: auto; margin: 0; padding: 6px 12px; font-size: 13px;
    background: #1E293B; border-color: rgba(245, 158, 11, 0.4); color: #FBBF24; text-align: center;
  }
  input, select {
    font: inherit; font-size: 14.5px; color: var(--ink); background: var(--surface-raised);
    border: 1px solid var(--line); border-radius: var(--radius); padding: 11px 14px;
    width: 100%; transition: border-color 0.15s ease, box-shadow 0.15s ease; outline: none;
  }
  input:focus, select:focus {
    border-color: var(--accent); box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.25);
  }
  button {
    font: inherit; font-size: 14.5px; font-weight: 500; border: 1px solid var(--line);
    background: var(--card); color: var(--ink); border-radius: var(--radius);
    padding: 12px 16px; width: 100%; text-align: left; margin-bottom: 8px;
    cursor: pointer; transition: all 0.15s ease; outline: none;
  }
  button:hover:not(:disabled) { border-color: var(--line-light); background: var(--card-hover); }
  button:active:not(:disabled) { transform: scale(0.99); }
  button:focus-visible { border-color: var(--accent); box-shadow: 0 0 0 3px rgba(99, 102, 241, 0.25); }
  button.selected { border-color: var(--accent); background: rgba(99, 102, 241, 0.18); color: #A5B4FC; font-weight: 600; }
  button.correct { border-color: var(--strong); background: var(--strong-bg); color: #34D399; font-weight: 600; }
  button.wrong { border-color: var(--weak); background: var(--weak-bg); color: #F87171; font-weight: 600; }
  button.primary {
    background: linear-gradient(135deg, #6366F1 0%, #4F46E5 100%);
    border-color: var(--accent); color: #FFFFFF;
    text-align: center; font-weight: 600; box-shadow: 0 4px 16px rgba(99, 102, 241, 0.3);
  }
  button.primary:hover:not(:disabled) {
    background: linear-gradient(135deg, #4F46E5 0%, #4338CA 100%);
    box-shadow: 0 6px 20px rgba(99, 102, 241, 0.45);
  }
  button.ghost { background: transparent; border-color: transparent; color: var(--muted); text-align: center; }
  button.ghost:hover:not(:disabled) { background: #1E293B; color: var(--ink); }
  button:disabled { opacity: 0.5; cursor: not-allowed; transform: none; }
  .bar { height: 6px; background: #1E293B; border-radius: 999px; overflow: hidden; margin: 12px 0 16px; }
  .bar > i { display: block; height: 100%; background: var(--accent); width: 0; transition: width 0.3s cubic-bezier(0.4, 0, 0.2, 1); border-radius: 999px; }
  .block { border-top: 1px solid var(--line); padding-top: 12px; margin-top: 12px; }
  .block:first-of-type { border-top: 0; margin-top: 0; padding-top: 0; }
  .block.done { opacity: .55; }
  .block .meta { font-size: 13px; color: var(--muted); }
  .qtext { font-size: 18px; font-weight: 600; margin: 4px 0 14px; color: var(--ink); line-height: 1.45; }
  .label { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-top: 14px; margin-bottom: 6px; }
  .timer { font-variant-numeric: tabular-nums; font-weight: 700; color: #818CF8; }
  .timer.warn { color: #F87171; }
  .jump { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 6px; }
  .jump .cell {
    width: 36px; height: 36px; padding: 0; margin: 0; border-radius: var(--radius-sm);
    font-size: 13px; font-weight: 500; display: inline-flex; align-items: center; justify-content: center;
    color: var(--muted); border: 1px solid var(--line); background: var(--card);
  }
  .jump .cell.answered { border-color: rgba(99, 102, 241, 0.4); color: #A5B4FC; background: rgba(99, 102, 241, 0.15); }
  .jump .cell.current { border-color: var(--accent); background: var(--accent); color: #FFFFFF; font-weight: 700; box-shadow: 0 2px 8px rgba(99, 102, 241, 0.4); }
  .footer-actions {
    position: fixed; bottom: 0; left: 0; right: 0; z-index: 20;
    background: rgba(11, 16, 32, 0.92); backdrop-filter: blur(16px);
    -webkit-backdrop-filter: blur(16px); border-top: 1px solid var(--line);
    padding: 12px 16px calc(12px + env(safe-area-inset-bottom));
    box-shadow: 0 -4px 20px rgba(0, 0, 0, 0.4);
  }
  .footer-actions > div { max-width: 560px; margin: 0 auto; display: flex; flex-direction: column; gap: 4px; }
  .hidden { display: none !important; }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 6px; }
  .chip {
    width: auto; margin: 0; padding: 7px 14px; border-radius: 999px;
    font-size: 13px; font-weight: 500; color: var(--muted); border: 1px solid var(--line);
    background: var(--surface-raised); cursor: pointer; transition: all 0.15s ease;
  }
  .chip:hover { border-color: var(--line-light); color: var(--ink); }
  .chip.on { border-color: var(--accent); background: var(--accent); color: #FFFFFF; font-weight: 600; }
  td .chip { margin-bottom: 0; }
  .spark { display: flex; align-items: flex-end; gap: 4px; height: 56px; margin: 14px 0 6px; }
  .spark > i { flex: 1; background: var(--accent); opacity: 0.35; border-radius: 4px 4px 0 0; transition: opacity 0.2s ease, height 0.3s ease; }
  .spark > i.now { opacity: 1; background: var(--accent); }
  .spark-axis { display: flex; gap: 4px; font-size: 11px; color: var(--muted); }
  .spark-axis > span { flex: 1; text-align: center; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; margin: 8px 0; }
  td { padding: 10px 0; border-bottom: 1px solid var(--line); color: var(--ink); }
  td:last-child { text-align: right; }
  ul { padding-left: 20px; margin: 8px 0; }
  li { margin-bottom: 4px; }
  code { background: rgba(99, 102, 241, 0.18); color: #A5B4FC; padding: 2px 6px; border-radius: 6px; font-size: 13px; font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; }

  /* Dashboard Styles */
  .dash-hero {
    background: linear-gradient(135deg, rgba(99, 102, 241, 0.15) 0%, rgba(139, 92, 246, 0.08) 100%);
    border: 1px solid rgba(99, 102, 241, 0.3);
    border-radius: var(--radius-lg);
    padding: 24px;
    margin-bottom: 16px;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.2);
  }
  .dash-cta-btn {
    display: flex; align-items: center; justify-content: center; gap: 8px;
    background: linear-gradient(135deg, #6366F1 0%, #4F46E5 100%); color: #FFFFFF; border: none; font-size: 15px; font-weight: 700;
    padding: 14px 20px; border-radius: var(--radius); cursor: pointer; transition: all 0.15s ease;
    box-shadow: 0 4px 16px rgba(99, 102, 241, 0.35); text-align: center; width: 100%;
  }
  .dash-cta-btn:hover { background: linear-gradient(135deg, #4F46E5 0%, #4338CA 100%); box-shadow: 0 6px 24px rgba(99, 102, 241, 0.5); }
  .dash-grid {
    display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-bottom: 16px;
  }
  @media (max-width: 480px) {
    .dash-grid { grid-template-columns: 1fr 1fr; gap: 10px; }
  }
  .dash-stat-card {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
    padding: 16px; box-shadow: var(--shadow-sm); display: flex; flex-direction: column; justify-content: space-between;
  }
  .dash-stat-card .stat-label { font-size: 11px; font-weight: 700; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); }
  .dash-stat-card .stat-value { font-size: 26px; font-weight: 800; letter-spacing: -0.03em; color: var(--ink); margin: 4px 0 2px; }
  .dash-stat-card .stat-subtext { font-size: 12px; color: var(--muted); }

  /* Daily Plan Styling */
  .daily-plan-header {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    padding: 22px;
    margin-bottom: 16px;
    box-shadow: var(--shadow-sm);
  }
  .daily-plan-header .title-row {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 4px;
  }
  .daily-plan-header h1 {
    font-size: 24px; font-weight: 800; letter-spacing: -0.03em; color: var(--ink); margin: 0;
  }
  .daily-plan-header .sub-context {
    font-size: 13.5px; font-weight: 500; color: var(--muted); margin-top: 2px;
  }
  .daily-plan-header .motivation-quote {
    font-size: 13.5px; color: #C7D2FE; margin: 12px 0 14px; padding: 10px 14px;
    background: rgba(99, 102, 241, 0.12); border-radius: var(--radius-sm); border-left: 3px solid var(--accent);
    line-height: 1.45; font-weight: 500;
  }
  .daily-plan-header .progress-labels {
    display: flex; justify-content: space-between; align-items: center; font-size: 13px; font-weight: 600; color: var(--ink);
  }

  /* Task Cards */
  .task-list {
    display: flex; flex-direction: column; gap: 12px; margin-bottom: 16px;
  }
  .task-card {
    background: var(--card);
    border: 1px solid var(--line);
    border-radius: var(--radius-lg);
    padding: 18px 20px;
    box-shadow: var(--shadow-sm);
    transition: all 0.15s ease;
  }
  .task-card.task-active {
    border-color: #6366F1;
    background: linear-gradient(180deg, #111827 0%, #151D2E 100%);
    box-shadow: 0 4px 16px rgba(99, 102, 241, 0.15);
  }
  .task-card.task-done {
    background: #0D1322;
    border-color: #1A2335;
  }
  .task-card-header {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 12px;
  }
  .task-num-badge {
    font-size: 12px; font-weight: 800; color: #A5B4FC; background: rgba(99, 102, 241, 0.2);
    padding: 3px 8px; border-radius: 6px; letter-spacing: 0.05em; font-variant-numeric: tabular-nums;
  }
  .task-card.task-done .task-num-badge {
    color: #34D399; background: var(--strong-bg);
  }
  .task-title {
    font-size: 16px; font-weight: 700; color: var(--ink); margin: 4px 0 2px; letter-spacing: -0.015em;
  }
  .task-card.task-done .task-title {
    color: #94A3B8;
  }
  .task-type-chip {
    font-size: 11.5px; font-weight: 600; padding: 2px 8px; border-radius: 999px;
    background: #1E293B; color: var(--muted); border: 1px solid #334155; white-space: nowrap;
  }
  .task-meta-line {
    font-size: 12.5px; color: var(--muted); display: flex; align-items: center; gap: 8px; margin-top: 2px;
  }
  .task-reason-box {
    margin-top: 10px; padding: 8px 12px; background: #0B1020; border-radius: var(--radius-sm);
    font-size: 13px; color: #94A3B8; border-left: 2px solid #334155;
  }
  .task-card.task-active .task-reason-box {
    background: rgba(99, 102, 241, 0.12); border-left-color: var(--accent); color: #C7D2FE;
  }
  .task-card-actions {
    display: flex; align-items: center; justify-content: space-between; margin-top: 14px; gap: 10px;
  }

  /* Practice & Syllabus Styling */
  .practice-hero {
    background: linear-gradient(135deg, rgba(99, 102, 241, 0.15) 0%, rgba(139, 92, 246, 0.08) 100%);
    border: 1px solid rgba(99, 102, 241, 0.35);
    border-radius: var(--radius-lg);
    padding: 24px;
    margin-bottom: 20px;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.2);
  }
  .practice-hero-title {
    font-size: 21px; font-weight: 800; color: var(--ink); margin: 4px 0 6px; letter-spacing: -0.02em;
  }
  .practice-hero-meta {
    font-size: 13.5px; color: var(--muted); margin-bottom: 16px; line-height: 1.45;
  }
  .syllabus-grid {
    display: grid; grid-template-columns: 1fr; gap: 14px; margin-top: 14px;
  }
  @media (min-width: 720px) {
    .syllabus-grid { grid-template-columns: 1fr 1fr; }
  }
  .syllabus-card {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
    padding: 20px; transition: all 0.15s ease; display: flex; flex-direction: column; justify-content: space-between;
  }
  .syllabus-card:hover { border-color: var(--line-light); box-shadow: var(--shadow-md); }
  .syllabus-card-header {
    display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; margin-bottom: 6px;
  }
  .syllabus-card-title {
    font-size: 16.5px; font-weight: 700; color: var(--ink); margin: 0;
  }
  .syllabus-card-desc {
    font-size: 13px; color: var(--muted); margin: 4px 0 12px; line-height: 1.45;
  }
  .syllabus-card-meta {
    font-size: 12px; color: var(--muted); margin-bottom: 12px; display: flex; align-items: center; justify-content: space-between;
  }
  .syllabus-card-actions {
    display: flex; gap: 8px; align-items: center;
  }
  .syllabus-card-actions button {
    margin: 0; font-size: 13px; padding: 8px 14px;
  }

  .option-card-list {
    display: flex; flex-direction: column; gap: 10px; margin: 16px 0;
  }
  .option-btn {
    display: flex; align-items: center; gap: 12px; padding: 14px 16px;
    background: var(--surface-raised); border: 1px solid var(--line); border-radius: var(--radius);
    font-size: 15px; font-weight: 500; color: #FFFFFF; cursor: pointer; text-align: left;
    transition: all 0.15s ease; outline: none; margin-bottom: 0; min-height: 52px; width: 100%;
  }
  .option-badge {
    width: 28px; height: 28px; border-radius: 8px; font-size: 13px; font-weight: 700;
    display: flex; align-items: center; justify-content: center; background: #1E293B;
    color: var(--muted); flex-shrink: 0; border: 1px solid #334155; transition: all 0.15s ease;
  }
  .option-btn:hover:not(:disabled) { border-color: #475569; background: #1C263B; }
  .option-btn.selected {
    border-color: var(--accent); background: rgba(99, 102, 241, 0.18); color: #A5B4FC; font-weight: 600;
  }
  .option-btn.selected .option-badge {
    background: var(--accent); color: #FFFFFF; border-color: var(--accent);
  }
  .option-btn.correct {
    border-color: var(--strong); background: var(--strong-bg); color: #34D399; font-weight: 600;
  }
  .option-btn.correct .option-badge {
    background: var(--strong); color: #FFFFFF; border-color: var(--strong);
  }
  .option-btn.wrong {
    border-color: var(--weak); background: var(--weak-bg); color: #F87171; font-weight: 600;
  }
  .option-btn.wrong .option-badge {
    background: var(--weak); color: #FFFFFF; border-color: var(--weak);
  }

  /* Landing Page Specific Styling */
  .landing-nav {
    display: flex; align-items: center; justify-content: space-between;
    padding: 14px 28px; background: rgba(11, 16, 32, 0.95); backdrop-filter: blur(16px);
    border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 50;
    margin: -24px -28px 32px -28px;
  }
  @media (max-width: 600px) {
    .landing-nav { padding: 12px 16px; margin: -16px -16px 24px -16px; }
  }
  .landing-nav .brand { display: flex; align-items: center; gap: 8px; font-weight: 800; font-size: 18px; color: var(--ink); text-decoration: none; }
  .landing-nav .nav-links { display: flex; align-items: center; gap: 20px; }
  .landing-nav .nav-link { color: var(--muted); text-decoration: none; font-size: 13.5px; font-weight: 500; transition: color 0.15s ease; cursor: pointer; }
  .landing-nav .nav-link:hover { color: var(--ink); }
  .landing-nav .nav-actions { display: flex; align-items: center; gap: 10px; }
  @media (max-width: 768px) {
    .landing-nav .nav-links { display: none; }
  }

  /* Section 4.1 Hero Grid (Wide 2-column composition) */
  .landing-hero-grid {
    display: grid; grid-template-columns: 1fr; gap: 32px; align-items: center;
    padding: 40px 28px; margin-bottom: 40px;
    background: radial-gradient(ellipse at 25% 10%, rgba(99, 102, 241, 0.18) 0%, rgba(17, 24, 39, 0) 70%), var(--card);
    border: 1px solid var(--line); border-radius: var(--radius-lg);
    box-shadow: var(--shadow-md);
  }
  @media (min-width: 860px) {
    .landing-hero-grid {
      grid-template-columns: 1.15fr 0.85fr;
      padding: 50px 36px;
      gap: 36px;
    }
  }
  .landing-hero-left { text-align: left; }
  .landing-hero-badge {
    display: inline-flex; align-items: center; gap: 6px; font-size: 12px; font-weight: 700;
    color: #A5B4FC; background: rgba(99, 102, 241, 0.18); border: 1px solid rgba(99, 102, 241, 0.35);
    padding: 4px 12px; border-radius: 999px; margin-bottom: 18px; letter-spacing: 0.04em; text-transform: uppercase;
  }
  .landing-hero-left h1 {
    font-size: 32px; font-weight: 800; letter-spacing: -0.035em; line-height: 1.2; color: var(--ink);
    margin: 0 0 16px;
  }
  @media (min-width: 860px) {
    .landing-hero-left h1 { font-size: 40px; }
  }
  .landing-hero-left p {
    font-size: 15.5px; color: var(--muted); margin: 0 0 24px; line-height: 1.55;
  }
  .landing-hero-ctas {
    display: flex; flex-direction: column; gap: 12px; margin-bottom: 24px;
  }
  @media (min-width: 480px) {
    .landing-hero-ctas { flex-direction: row; }
    .landing-hero-ctas button { width: auto; }
  }
  .landing-hero-trust {
    display: flex; flex-wrap: wrap; gap: 16px; font-size: 13px; color: #CBD5E1;
  }
  .landing-hero-trust span { display: inline-flex; align-items: center; gap: 5px; }

  /* Interactive Hero Preview Card (Section 4.1 Right) */
  .hero-preview-card {
    background: var(--surface-raised);
    border: 1px solid var(--line-light);
    border-radius: var(--radius);
    padding: 22px;
    box-shadow: var(--shadow-lg);
    display: flex;
    flex-direction: column;
    gap: 12px;
  }
  .hero-preview-header {
    display: flex; align-items: center; justify-content: space-between;
    padding-bottom: 12px; border-bottom: 1px solid var(--line);
  }
  .hero-preview-q {
    font-size: 15.5px; font-weight: 600; color: var(--ink); line-height: 1.45; margin: 4px 0 10px;
  }
  .hero-preview-options {
    display: flex; flex-direction: column; gap: 8px;
  }
  .hero-preview-opt {
    display: flex; align-items: center; gap: 10px; padding: 10px 14px;
    background: var(--surface); border: 1px solid var(--line); border-radius: var(--radius-sm);
    color: var(--ink); font-size: 14px; font-weight: 500; cursor: pointer;
    transition: all 0.15s ease; text-align: left; width: 100%; margin: 0;
  }
  .hero-preview-opt:hover {
    border-color: var(--accent); background: rgba(99, 102, 241, 0.12);
  }
  .hero-preview-opt.correct {
    border-color: var(--success); background: var(--success-bg); color: #34D399; font-weight: 600;
  }
  .hero-preview-opt.wrong {
    border-color: var(--error); background: var(--error-bg); color: #F87171; font-weight: 600;
  }
  .hero-preview-feedback {
    background: #0B1020; border: 1px solid var(--line); border-radius: var(--radius-sm);
    padding: 10px 12px; font-size: 13px; line-height: 1.45;
  }

  /* Two-column layout for landing sections side-by-side */
  .landing-row-2 {
    display: grid; grid-template-columns: 1fr; gap: 24px; margin-bottom: 36px;
  }
  @media (min-width: 800px) { .landing-row-2 { grid-template-columns: 1fr 1fr; } }

  /* Feature Sections */
  .section-header { margin-bottom: 20px; }
  .section-title { font-size: 22px; font-weight: 800; color: var(--ink); margin: 0 0 8px; letter-spacing: -0.025em; }
  .section-subtitle { font-size: 14.5px; color: var(--muted); margin: 0; line-height: 1.5; max-width: 600px; }

  /* 3-column feature grid */
  .landing-grid-2 { display: grid; grid-template-columns: 1fr; gap: 14px; margin-bottom: 32px; }
  @media (min-width: 560px) { .landing-grid-2 { grid-template-columns: 1fr 1fr; } }
  @media (min-width: 900px) { .landing-grid-2 { grid-template-columns: 1fr 1fr 1fr; } }

  .landing-feature-card {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius-lg);
    padding: 22px 22px; transition: all 0.15s ease;
  }
  .landing-feature-card:hover { border-color: var(--line-light); box-shadow: var(--shadow-md); transform: translateY(-1px); }
  .landing-feature-icon {
    width: 40px; height: 40px; border-radius: 10px; background: rgba(99, 102, 241, 0.15); color: #818CF8;
    display: flex; align-items: center; justify-content: center; font-weight: 800; font-size: 18px; margin-bottom: 12px;
    border: 1px solid rgba(99, 102, 241, 0.3);
  }
  .landing-feature-title { font-size: 16px; font-weight: 700; color: var(--ink); margin: 0 0 6px; }
  .landing-feature-desc { font-size: 13.5px; color: var(--muted); margin: 0; line-height: 1.5; }

  /* Steps Component */
  .step-list { display: grid; grid-template-columns: 1fr; gap: 12px; margin-bottom: 0; }
  @media (min-width: 800px) { .step-list { grid-template-columns: 1fr 1fr; } }
  .step-item {
    background: var(--card); border: 1px solid var(--line); border-radius: var(--radius);
    padding: 16px 18px; display: flex; align-items: flex-start; gap: 14px;
  }
  .step-num {
    font-size: 12px; font-weight: 800; color: #818CF8; background: rgba(99, 102, 241, 0.2);
    padding: 4px 9px; border-radius: 6px; letter-spacing: 0.05em; font-variant-numeric: tabular-nums; flex-shrink: 0;
  }
  .step-content { flex: 1; }
  .step-title { font-size: 15px; font-weight: 700; color: var(--ink); margin: 0 0 3px; }
  .step-desc { font-size: 13px; color: var(--muted); margin: 0; line-height: 1.45; }

  /* Pricing Table */
  .pricing-table { width: 100%; border-collapse: collapse; margin-top: 16px; font-size: 14px; }
  .pricing-table th, .pricing-table td { padding: 12px 16px; text-align: left; border-bottom: 1px solid var(--line); }
  .pricing-table th { color: var(--muted); font-size: 11.5px; text-transform: uppercase; letter-spacing: 0.05em; }
  .pricing-table td:nth-child(2), .pricing-table td:nth-child(3) { text-align: center; width: 22%; }
  .pricing-table .check { color: var(--strong); font-weight: 800; }
  .pricing-table .dash { color: var(--muted); }

  /* Footer */
  .landing-footer {
    border-top: 1px solid var(--line); padding: 28px 0 16px; margin-top: 40px;
    display: flex; flex-direction: column; gap: 16px; font-size: 13px; color: var(--muted);
  }
  @media (min-width: 560px) {
    .landing-footer { flex-direction: row; justify-content: space-between; align-items: center; }
  }
</style>"""

    content = content[:style_start] + new_css + content[style_end:]

    # 2. Replace Header & add mobile nav
    old_header_markup = """<header>
  <h1>CSCA Prep</h1>
  <span class="days" id="headerMeta"></span>
</header>
<div id="net-banner">
  <span id="net-text"></span>
  <button type="button" id="net-retry">Try again</button>
</div>
<main id="app"><p class="muted">Loading…</p></main>
<div class="footer-actions"><div id="actions"></div></div>"""

    new_header_markup = """<header id="mainHeader">
  <div class="header-left">
    <a href="#" class="brand" onclick="navigateHome(); return false;">
      CSCA Prep <span class="brand-badge">EXAM ACE</span>
    </a>
    <nav class="nav-links" id="mainNav">
      <a class="nav-item" data-nav="home" onclick="loadHome()">Today's Plan</a>
      <a class="nav-item" data-nav="practice" onclick="showTopics()">Practice</a>
      <a class="nav-item" data-nav="mocks" onclick="showMocks()">Mock Tests</a>
      <a class="nav-item" data-nav="progress" onclick="showProgress()">Progress</a>
      <a class="nav-item" data-nav="roadmap" onclick="showRoadmap()">Roadmap</a>
      <a class="nav-item" data-nav="account" onclick="showAccount()">Account</a>
    </nav>
  </div>
  <div class="header-right">
    <span class="days" id="headerMeta"></span>
  </div>
</header>
<div id="net-banner">
  <span id="net-text"></span>
  <button type="button" id="net-retry">Try again</button>
</div>
<main id="app"><p class="muted">Loading…</p></main>
<div class="footer-actions"><div id="actions"></div></div>
<nav class="mobile-nav" id="mobileNav">
  <button class="mobile-nav-btn" data-nav="home" onclick="loadHome()">
    <span class="mobile-nav-icon">📅</span>
    <span>Plan</span>
  </button>
  <button class="mobile-nav-btn" data-nav="practice" onclick="showTopics()">
    <span class="mobile-nav-icon">🎯</span>
    <span>Practice</span>
  </button>
  <button class="mobile-nav-btn" data-nav="mocks" onclick="showMocks()">
    <span class="mobile-nav-icon">📝</span>
    <span>Mocks</span>
  </button>
  <button class="mobile-nav-btn" data-nav="progress" onclick="showProgress()">
    <span class="mobile-nav-icon">📊</span>
    <span>Progress</span>
  </button>
  <button class="mobile-nav-btn" data-nav="account" onclick="showAccount()">
    <span class="mobile-nav-icon">👤</span>
    <span>Account</span>
  </button>
</nav>"""

    if old_header_markup in content:
        content = content.replace(old_header_markup, new_header_markup)

    # 3. Add Navigation helpers right above showBanner
    nav_helpers = """function navigateHome() {
  if (state.account || state.guest) loadHome();
  else showLanding();
}

function setActiveNav(key) {
  document.querySelectorAll('#mainNav .nav-item').forEach(el => {
    el.classList.toggle('active', el.dataset.nav === key);
  });
  document.querySelectorAll('#mobileNav .mobile-nav-btn').forEach(el => {
    el.classList.toggle('active', el.dataset.nav === key);
  });
  const mobNav = document.getElementById('mobileNav');
  if (mobNav) {
    if (key === 'landing' || key === 'running') {
      mobNav.classList.remove('active');
      document.body.classList.remove('has-mobile-nav');
    } else {
      mobNav.classList.add('active');
      document.body.classList.add('has-mobile-nav');
    }
  }
  const mainHeader = document.getElementById('mainHeader');
  if (mainHeader) {
    mainHeader.style.display = (key === 'landing') ? 'none' : 'flex';
  }
}

function handleHeroPreviewPick(button, option, isCorrect) {
  const container = document.getElementById('heroPreviewOptions');
  const feedback = document.getElementById('heroPreviewFeedback');
  if (!container || !feedback) return;
  container.querySelectorAll('.hero-preview-opt').forEach(btn => {
    btn.classList.remove('correct', 'wrong');
  });
  if (isCorrect) {
    button.classList.add('correct');
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:var(--success); font-weight:700; margin-bottom:4px;">✓ Correct! Option B (1/6)</div>
      <div style="color:var(--muted); font-size:12.5px;">
        Favorable sums ≥ 10: (4,6), (5,5), (5,6), (6,4), (6,5), (6,6) = 6 outcomes out of 36. Probability = 6/36 = 1/6.
      </div>`;
  } else {
    button.classList.add('wrong');
    container.querySelectorAll('.hero-preview-opt').forEach(btn => {
      if (btn.textContent.includes('1/6')) btn.classList.add('correct');
    });
    feedback.style.display = 'block';
    feedback.innerHTML = `
      <div style="color:#F87171; font-weight:700; margin-bottom:4px;">✕ Incorrect (Option ${option})</div>
      <div style="color:var(--muted); font-size:12.5px;">
        Common trap: Missing symmetric pairs like (4,6) and (6,4) or missing (5,5). Correct is <b>B (1/6)</b>. In Exam Ace, this unlocks a 60s micro-lesson and twin question!
      </div>`;
  }
}

/* One visible place for "the network went away" and "your session is gone","""

    target_banner = '/* One visible place for "the network went away" and "your session is gone",'
    if target_banner in content and "function setActiveNav" not in content:
        content = content.replace(target_banner, nav_helpers)

    # 4. Replace showLanding() function
    landing_start = content.index("function showLanding() {")
    # find closing brace of showLanding
    landing_end = content.index("\n/* ------------------------------------------------------------- onboarding */", landing_start)

    new_landing = """function showLanding() {
  setActiveNav('landing');
  headerMeta.textContent = '';
  
  app.innerHTML = html`
    <!-- LANDING HEADER / NAVIGATION -->
    <header class="landing-nav">
      <a href="#" onclick="showLanding(); return false;" class="brand">
        CSCA Prep <span class="brand-badge">EXAM ACE</span>
      </a>
      <div class="nav-links">
        <a class="nav-link" onclick="document.getElementById('sec-practice').scrollIntoView({behavior:'smooth'})">Practice</a>
        <a class="nav-link" onclick="document.getElementById('sec-diagnostic').scrollIntoView({behavior:'smooth'})">Diagnostic</a>
        <a class="nav-link" onclick="document.getElementById('sec-how').scrollIntoView({behavior:'smooth'})">How It Works</a>
        <a class="nav-link" onclick="document.getElementById('sec-mistakes').scrollIntoView({behavior:'smooth'})">Methodology</a>
        <a class="nav-link" onclick="document.getElementById('sec-pricing').scrollIntoView({behavior:'smooth'})">Pricing</a>
      </div>
      <div class="nav-actions">
        <button class="ghost" style="width:auto; margin:0; padding:7px 14px; font-size:13.5px;" onclick="showAuth('login')">Log in</button>
        <button class="primary" style="width:auto; margin:0; padding:7px 18px; font-size:13.5px;" onclick="startFreeDiagnosticLanding()">Start free →</button>
      </div>
    </header>

    <!-- 4.1 HERO SECTION WITH BALANCED 2-COLUMN WIDE LAYOUT -->
    <div class="landing-hero-grid">
      <div class="landing-hero-left">
        <div class="landing-hero-badge">⚡ Intelligent CSCA Preparation</div>
        <h1>Never wonder what to study next for your CSCA exam.</h1>
        <p>Master every exam topic with personalized daily plans, independent topic drills, and a mistake-to-learning loop that turns wrong answers into score improvements.</p>
        
        <div class="landing-hero-ctas">
          <button class="dash-cta-btn" onclick="startFreePracticeLanding('Sets and Inequalities')">
            Start free practice →
          </button>
          <button class="ghost" style="border: 1px solid var(--line-light); text-align:center; font-weight:600; justify-content:center;" onclick="startFreeDiagnosticLanding()">
            Take free diagnostic test
          </button>
        </div>

        <div class="landing-hero-trust">
          <span>✓ No credit card required</span>
          <span>✓ Instant guest access</span>
          <span>✓ Full syllabus coverage</span>
          <span>✓ Deterministic guidance</span>
        </div>
      </div>

      <!-- RIGHT COLUMN: INTERACTIVE PRODUCT PREVIEW CARD -->
      <div class="hero-preview-card">
        <div class="hero-preview-header">
          <div style="display:flex; align-items:center; gap:8px;">
            <span style="display:inline-block; width:8px; height:8px; border-radius:50%; background:var(--success);"></span>
            <span style="font-size:12px; font-weight:700; color:#A5B4FC; text-transform:uppercase; letter-spacing:0.04em;">Interactive Practice Drill</span>
          </div>
          <span class="pill" style="font-size:11px; padding:2px 8px;">Probability</span>
        </div>
        
        <div style="font-size:12px; color:var(--muted); margin-top:4px;">
          Module: Probability & Statistics · Classical Probability
        </div>
        
        <p class="hero-preview-q">
          Two fair six-sided dice are rolled simultaneously. What is the probability that the sum of the numbers obtained is at least 10?
        </p>

        <div class="hero-preview-options" id="heroPreviewOptions">
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'A', false)">
            <span class="option-badge">A</span> <span>1/4</span>
          </button>
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'B', true)">
            <span class="option-badge">B</span> <span>1/6</span>
          </button>
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'C', false)">
            <span class="option-badge">C</span> <span>5/36</span>
          </button>
          <button class="hero-preview-opt" onclick="handleHeroPreviewPick(this, 'D', false)">
            <span class="option-badge">D</span> <span>7/36</span>
          </button>
        </div>

        <div class="hero-preview-feedback" id="heroPreviewFeedback" style="display:none;"></div>

        <div style="display:flex; justify-content:space-between; align-items:center; margin-top:8px; padding-top:10px; border-top:1px solid var(--line);">
          <span style="font-size:11.5px; color:var(--muted);">Tap an answer to see instant analysis</span>
          <button class="ghost" style="width:auto; margin:0; padding:4px 10px; font-size:12px; color:#818CF8;" onclick="startFreePracticeLanding('Probability and Statistics')">
            Open full drill →
          </button>
        </div>
      </div>
    </div>

    <!-- 4.2 PRACTICE PREVIEW & INDEPENDENT TOPIC PRACTICE -->
    <div id="sec-practice" style="margin-bottom:40px;">
      <div class="section-header">
        <div class="row" style="margin-bottom:6px;">
          <span class="pill free">INDEPENDENT TOPIC PRACTICE</span>
          <span class="muted" style="font-size:12.5px;">No Diagnostic Required</span>
        </div>
        <h2 class="section-title">Practice every CSCA topic on demand</h2>
        <p class="section-subtitle">Deliberately target any exam module or individual skill. You are never restricted to only practicing diagnostic mistakes.</p>
      </div>

      <div class="syllabus-grid">
        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">Sets and Inequalities</h3>
              <span class="pill" style="font-size:11px;">8 Core Skills</span>
            </div>
            <p class="syllabus-card-desc">Set representation, roster form, intersections, unions, intervals, quadratic and rational inequalities.</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>Exam Weight: High</span>
              <span>Practice Bank: Available</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Sets and Inequalities')">Practice Topic →</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">Functions</h3>
              <span class="pill" style="font-size:11px;">24 Core Skills</span>
            </div>
            <p class="syllabus-card-desc">Domain & range, parity, monotonicity, inverse functions, arithmetic & geometric sequences, trigonometry.</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>Exam Weight: Core</span>
              <span>Practice Bank: Available</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Functions')">Practice Topic →</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">Geometry and Algebra</h3>
              <span class="pill" style="font-size:11px;">25 Core Skills</span>
            </div>
            <p class="syllabus-card-desc">Coordinate geometry, distance formulas, slopes, angles of inclination, equations of lines & circles, vectors.</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>Exam Weight: Core</span>
              <span>Practice Bank: Available</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Geometry and Algebra')">Practice Topic →</button>
            </div>
          </div>
        </div>

        <div class="syllabus-card">
          <div>
            <div class="syllabus-card-header">
              <h3 class="syllabus-card-title">Probability and Statistics</h3>
              <span class="pill" style="font-size:11px;">9 Core Skills</span>
            </div>
            <p class="syllabus-card-desc">Classical probability, independent events, complement rule, mean, median, variance, and standard deviation.</p>
          </div>
          <div>
            <div class="syllabus-card-meta">
              <span>Exam Weight: High</span>
              <span>Practice Bank: Available</span>
            </div>
            <div class="syllabus-card-actions">
              <button class="primary" onclick="startFreePracticeLanding('Probability and Statistics')">Practice Topic →</button>
            </div>
          </div>
        </div>
      </div>

      <div style="margin-top:16px; text-align:center;">
        <button class="ghost" style="width:auto; margin:0 auto; font-size:13.5px; border:1px solid var(--line-light); padding:10px 20px;" onclick="startFreePracticeLanding('Mathematics')">
          Or launch a mixed 10-question practice drill across all topics →
        </button>
      </div>
    </div>

    <!-- HOW IT WORKS & DIAGNOSTIC (HORIZONTAL BALANCED SECTIONS) -->
    <div class="landing-row-2" id="sec-how" style="margin-bottom:40px;">
      <div class="card" style="margin-bottom:0;">
        <div class="row" style="margin-bottom:8px;">
          <span class="pill free">METHODICAL ROADMAP</span>
        </div>
        <h2 class="section-title">How Exam Ace works</h2>
        <p class="section-subtitle" style="margin-bottom:16px;">Five deterministic steps from your baseline to your target score:</p>

        <div class="step-list" style="grid-template-columns:1fr;">
          <div class="step-item">
            <span class="step-num">01</span>
            <div class="step-content">
              <div class="step-title">Diagnostic Test</div>
              <div class="step-desc">Establish your current score across syllabus topics in 10 minutes.</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">02</span>
            <div class="step-content">
              <div class="step-title">Personalized Roadmap</div>
              <div class="step-desc">Calculates your target gap and maps realistic weekly milestones to exam day.</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">03</span>
            <div class="step-content">
              <div class="step-title">Daily Structured Plan</div>
              <div class="step-desc">Tells you exactly what to study today in manageable 15-45 minute blocks.</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">04</span>
            <div class="step-content">
              <div class="step-title">Mistake Remediation</div>
              <div class="step-desc">Every wrong answer unlocks a 60-second micro-lesson and twin question.</div>
            </div>
          </div>
          <div class="step-item">
            <span class="step-num">05</span>
            <div class="step-content">
              <div class="step-title">Full Mock Simulation</div>
              <div class="step-desc">Timed mock papers measure true readiness under real exam pressure.</div>
            </div>
          </div>
        </div>
      </div>

      <!-- DIAGNOSTIC EVALUATION PREVIEW -->
      <div class="card" id="sec-diagnostic" style="margin-bottom:0; background: linear-gradient(135deg, rgba(99, 102, 241, 0.12) 0%, rgba(139, 92, 246, 0.06) 100%); border-color: rgba(99, 102, 241, 0.35);">
        <div class="row" style="margin-bottom:8px;">
          <span class="pill free">10-MIN EVALUATION</span>
          <span class="muted" style="font-size:12px;">Diagnostic Test</span>
        </div>
        <h2 class="section-title">Measure your starting score</h2>
        <p class="section-subtitle" style="margin-bottom:16px;">Take a free diagnostic test to pinpoint your exact strengths and target gap.</p>

        <div class="dash-grid" style="margin: 16px 0 20px;">
          <div class="dash-stat-card">
            <div class="stat-label">Target Score Gap</div>
            <div class="stat-value" style="color:#818CF8;">Calculated</div>
            <div class="stat-subtext">Points between now and goal</div>
          </div>
          <div class="dash-stat-card">
            <div class="stat-label">Weak Topics</div>
            <div class="stat-value" style="color:#34D399;">Identified</div>
            <div class="stat-subtext">Across 4 syllabus modules</div>
          </div>
        </div>

        <div style="background:var(--card); border:1px solid var(--line); border-radius:var(--radius); padding:16px; margin-bottom:18px;">
          <div style="font-size:13.5px; font-weight:700; color:var(--ink); margin-bottom:4px;">No Guesswork</div>
          <div style="font-size:13px; color:var(--muted); line-height:1.45;">The diagnostic builds an initial adaptive roadmap. Missed days or new mock scores recalculate future tasks automatically.</div>
        </div>

        <button class="dash-cta-btn" onclick="startFreeDiagnosticLanding()">
          Start free diagnostic test →
        </button>
      </div>
    </div>

    <!-- MISTAKES-TO-LEARNING SECTION (4.2 & 4.3) -->
    <div id="sec-mistakes" class="card" style="border-color: rgba(99, 102, 241, 0.3); margin-bottom:40px;">
      <div class="section-header">
        <div class="row" style="margin-bottom:6px;">
          <span class="pill strong">LEARNING METHODOLOGY</span>
        </div>
        <h2 class="section-title">The Mistake-to-Learning Loop</h2>
        <p class="section-subtitle">We don't just tell you that you were wrong. We cure the misunderstanding with micro-lessons and twin questions.</p>
      </div>

      <div class="landing-grid-2" style="margin-bottom:0;">
        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#EF4444; background:rgba(239, 68, 68, 0.15); border-color:rgba(239, 68, 68, 0.3);">✕</div>
          <div class="landing-feature-title">1. Understand the Mistake</div>
          <div class="landing-feature-desc">Explanations diagnose why your specific option was incorrect and highlight the underlying concept trap.</div>
        </div>

        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#818CF8; background:rgba(99, 102, 241, 0.15); border-color:rgba(99, 102, 241, 0.3);">📖</div>
          <div class="landing-feature-title">2. 60-Second Micro-Lesson</div>
          <div class="landing-feature-desc">Bite-sized theory card with the essential formula, a worked example, the common trap, and what to remember.</div>
        </div>

        <div class="landing-feature-card">
          <div class="landing-feature-icon" style="color:#22C55E; background:rgba(34, 197, 94, 0.15); border-color:rgba(34, 197, 94, 0.3);">✓</div>
          <div class="landing-feature-title">3. Twin Question Practice</div>
          <div class="landing-feature-desc">Immediately solve a twin question testing the exact same skill to lock in the learning and increase your mastery.</div>
        </div>
      </div>
    </div>

    <!-- FREE VS PREMIUM (PRD §22 & Docx §8) -->
    <div class="card" id="sec-pricing" style="margin-bottom:40px;">
      <div class="section-header">
        <div class="row" style="margin-bottom:6px;">
          <span class="pill free">TRANSPARENT ACCESS</span>
        </div>
        <h2 class="section-title">Free vs Premium Access</h2>
        <p class="section-subtitle">The free version is a genuinely complete preparation tool. Premium provides adaptive replanning, expanded mock tests, and deep mistake analytics.</p>
      </div>

      <table class="pricing-table">
        <thead>
          <tr>
            <th>Preparation Feature</th>
            <th>Free Plan</th>
            <th>Premium ($9.99/mo)</th>
          </tr>
        </thead>
        <tbody>
          <tr>
            <td>Diagnostic Evaluation & Target Gap</td>
            <td class="check">✓ Full</td>
            <td class="check">✓ Full</td>
          </tr>
          <tr>
            <td>Independent Topic Practice (All 4 Modules)</td>
            <td class="check">✓ Unlimited</td>
            <td class="check">✓ Unlimited</td>
          </tr>
          <tr>
            <td>Mistake Explanations & Micro-Lessons</td>
            <td class="check">✓ Included</td>
            <td class="check">✓ Included</td>
          </tr>
          <tr>
            <td>Twin Questions on Mistakes</td>
            <td class="check">✓ Included</td>
            <td class="check">✓ Included</td>
          </tr>
          <tr>
            <td>Personalized Daily Plan</td>
            <td class="check">✓ Included</td>
            <td class="check">✓ Adaptive Replanning</td>
          </tr>
          <tr>
            <td>Full-Length Timed Mock Tests</td>
            <td style="font-weight:600; color:var(--ink);">First 2 Mock Papers</td>
            <td class="check">Complete Mock Library</td>
          </tr>
          <tr>
            <td>Mistake History Depth</td>
            <td style="font-weight:600; color:var(--ink);">Last 10 Mistakes</td>
            <td class="check">Unlimited History</td>
          </tr>
          <tr>
            <td>Trap Analysis & Advanced Breakdown</td>
            <td class="dash">—</td>
            <td class="check">✓ Full Analytics</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- FINAL CALL TO ACTION -->
    <div class="card" style="text-align:center; padding:44px 24px; background: linear-gradient(135deg, rgba(99, 102, 241, 0.16) 0%, rgba(139, 92, 246, 0.1) 100%); border-color: rgba(99, 102, 241, 0.35);">
      <h2 style="font-size:28px; font-weight:800; color:var(--ink); margin:0 0 8px; letter-spacing:-0.025em;">Start preparing for your CSCA exam today</h2>
      <p class="muted" style="margin:0 auto 24px; max-width:520px; font-size:15px;">Experience the difference of structured preparation. Try independent topic practice or take the diagnostic test right now without signing up.</p>

      <div style="display:flex; flex-direction:column; gap:12px; max-width:440px; margin:0 auto;">
        <button class="dash-cta-btn" onclick="startFreePracticeLanding('Mathematics')">
          Try free practice now →
        </button>
        <button class="ghost" style="border:1px solid var(--line-light); text-align:center; font-weight:600;" onclick="startFreeDiagnosticLanding()">
          Take free diagnostic test
        </button>
      </div>
    </div>

    <!-- LANDING FOOTER -->
    <footer class="landing-footer">
      <div>CSCA Prep © 2026 · Exam Ace Preparation Platform</div>
      <div style="display:flex; gap:20px; flex-wrap:wrap;">
        <a style="color:var(--muted); text-decoration:none;" onclick="startFreePracticeLanding('Mathematics')" href="#">Practice</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="startFreeDiagnosticLanding()" href="#">Diagnostic</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="showAuth('login')" href="#">Log in</a>
        <a style="color:var(--muted); text-decoration:none;" onclick="showAuth('signup')" href="#">Create account</a>
      </div>
    </footer>`;

  setActions([]);
}"""

    content = content[:landing_start] + new_landing + content[landing_end:]

    # 5. Replace Topic Practice section (showTopics through showDrillSummary)
    topics_start = content.index("async function showTopics() {")
    mocks_start = content.index("/* ------------------------------------------------------------- mock tests */")

    new_practice = """async function showTopics() {
  setActiveNav('practice');
  const mastery = await api('/api/mastery');
  const practiceData = await api('/api/practice?count=0');
  state.topics = practiceData.topics || [];
  state.topicSkills = practiceData.topicSkills || {};
  
  const byKey = Object.fromEntries(Object.values(mastery.topics || {}).map((t) => [t.key, t]));
  const weakTopics = Object.values(mastery.topics || {})
    .filter((t) => t.attempts && t.score < 0.70)
    .sort((a, b) => a.score - b.score);

  headerMeta.textContent = 'Topic Practice';

  const topicMeta = {
    'Sets and Inequalities': {
      desc: 'Set operations, roster form, intervals, quadratic and rational inequalities.',
      icon: '📐',
    },
    'Functions': {
      desc: 'Domain, range, parity, composition, inverse functions, sequences and trigonometry.',
      icon: '📈',
    },
    'Geometry and Algebra': {
      desc: 'Coordinate geometry, slope, distance formulas, lines, circles and vectors.',
      icon: '📏',
    },
    'Probability and Statistics': {
      desc: 'Classical probability, independent events, expected values, mean, variance.',
      icon: '📊',
    },
  };

  app.innerHTML = html`
    <!-- TOP HEADER -->
    <div style="margin-bottom: 20px;">
      <div class="row" style="align-items:flex-start;">
        <div>
          <h1 style="font-size:24px; font-weight:800; letter-spacing:-0.03em; color:var(--ink); margin:0 0 4px;">Independent Practice</h1>
          <p class="muted" style="margin:0;">Deliberately practice any syllabus topic or skill independently — without prerequisites.</p>
        </div>
        <span class="pill free">Full Syllabus</span>
      </div>
    </div>

    <!-- QUICK PRACTICE HERO -->
    <div class="practice-hero">
      <div class="row" style="margin-bottom:6px;">
        <span class="pill free" style="background:rgba(99,102,241,0.2); color:#A5B4FC; border-color:rgba(99,102,241,0.35);">QUICK PRACTICE</span>
        <span class="muted" style="font-size:12.5px;">10 Questions · ~12 min</span>
      </div>
      <div class="practice-hero-title">Mixed Topic Practice Drill</div>
      <div class="practice-hero-meta">Start a mixed session across all CSCA topics immediately. Questions are prioritized to reinforce your weak areas.</div>
      <button class="dash-cta-btn" onclick="startDrill('${state.topics[0] || 'Mathematics'}', 10, 'any', '')">
        Start mixed drill (10 questions) →
      </button>
    </div>

    <!-- FOCUS AREAS IF WEAK TOPICS EXIST -->
    ${weakTopics.length ? html`
      <div class="card feedback-card-warning" style="margin-bottom:20px;">
        <div class="row" style="margin-bottom:8px;">
          <h2 style="font-size:16px; font-weight:700; margin:0; color:#F59E0B;">Priority Focus Areas</h2>
          <span class="pill weak">Needs Attention</span>
        </div>
        <p class="muted" style="color:#FBBF24; margin:0 0 12px; font-size:13.5px;">
          Topics where your current accuracy is below 70%. Drilling these yields the fastest score improvements:
        </p>
        ${weakTopics.slice(0, 3).map((item) => html`
          <div class="block" style="border-color:rgba(245, 158, 11, 0.25);">
            <div class="row">
              <b style="color:var(--ink);">${item.key}</b>
              <span style="font-size:13.5px; font-weight:700; color:#FBBF24;">${pct(item.score)}</span>
            </div>
            <div class="meta muted" style="margin-top:2px;">${item.attempts} attempts · ${item.correct} correct</div>
            <div style="margin-top:8px;">
              <button class="ghost" style="width:auto; margin:0; background:rgba(245, 158, 11, 0.15); border:1px solid rgba(245, 158, 11, 0.35); color:#FBBF24; font-weight:600; padding:6px 14px; font-size:13px;" onclick="showTopicSetup('${item.key}')">
                Drill ${item.key} →
              </button>
            </div>
          </div>
        `).join('')}
      </div>
    ` : ''}

    <!-- ALL SYLLABUS TOPICS -->
    <div class="card" style="margin-bottom:20px;">
      <h2 style="font-size:18px; margin:0 0 6px;">CSCA Exam Modules</h2>
      <p class="muted" style="margin-bottom:16px;">Select an exam module to start a topic drill or focus on a specific skill:</p>

      <div class="syllabus-grid">
        ${state.topics.map((name) => {
          const stats = byKey[name];
          const scorePct = stats && stats.attempts ? Math.round(stats.score * 100) : 0;
          const statusTag = stats && stats.attempts
            ? statusPill(stats.status, stats.statusLabel)
            : '<span class="pill">Not started</span>';
          const meta = topicMeta[name] || { desc: 'Comprehensive practice questions covering official exam syllabus competencies.', icon: '📚' };
          const skills = (state.topicSkills && state.topicSkills[name]) || [];

          return html`
            <div class="syllabus-card">
              <div>
                <div class="syllabus-card-header">
                  <div>
                    <span style="font-size:20px; margin-right:6px;">${meta.icon}</span>
                    <h3 class="syllabus-card-title" style="display:inline;">${name}</h3>
                  </div>
                  ${statusTag}
                </div>
                <p class="syllabus-card-desc">${meta.desc}</p>
                ${stats && stats.attempts ? html`
                  <div class="bar" style="margin:8px 0 6px;"><i style="width:${scorePct}%;"></i></div>
                  <div class="syllabus-card-meta">
                    <span>${scorePct}% mastery score</span>
                    <span>${stats.attempts} answered (${stats.correct} correct)</span>
                  </div>
                ` : html`
                  <div class="syllabus-card-meta">
                    <span>${skills.length ? `${skills.length} skills in module` : 'Full question bank'}</span>
                    <span>Ready for practice</span>
                  </div>
                `}
              </div>

              <div class="syllabus-card-actions" style="margin-top:10px;">
                <button class="primary" style="flex:1;" onclick="showTopicSetup('${name}')">
                  Practice Topic →
                </button>
              </div>
            </div>`;
        }).join('')}
      </div>
    </div>`;

  setActions([{ label: 'Back to plan', variant: 'primary', onClick: loadHome }]);
}

function showTopicSetup(topic, size = 5, difficulty = 'any', skill = '') {
  setActiveNav('practice');
  const estMinutes = Math.round(size * 1.2);
  const skills = (state.topicSkills && state.topicSkills[topic]) || [];

  app.innerHTML = html`
    <div class="app-inner">
      <div class="card">
        <div class="row" style="margin-bottom:8px;">
          <div>
            <h2 style="font-size:22px; margin:0 0 4px;">${topic}</h2>
            <div class="muted" style="font-size:13.5px;">Configure your independent topic drill session.</div>
          </div>
          <span class="pill free">Topic Drill</span>
        </div>

        <!-- SKILL SELECTION FILTER -->
        ${skills.length ? html`
          <div class="label">Specific Skill / Competency</div>
          <select id="drill-skill-select" style="margin-bottom:16px;">
            <option value="" ${skill === '' ? 'selected' : ''}>All skills in ${topic} (${skills.length} skills)</option>
            ${skills.map((s) => `
              <option value="${s}" ${skill === s ? 'selected' : ''}>${s.replace(/_/g, ' ')}</option>
            `).join('')}
          </select>
        ` : ''}

        <!-- QUESTION COUNT -->
        <div class="label">Question Count</div>
        <div class="chips" id="drill-size" style="margin-bottom:16px;">
          ${DRILL_SIZES.map((val) => `
            <button class="chip ${val === size ? 'on' : ''}" data-size="${val}">
              ${val} questions (~${Math.round(val * 1.2)} min)
            </button>
          `).join('')}
        </div>

        <!-- DIFFICULTY LEVEL -->
        <div class="label">Difficulty</div>
        <div class="chips" id="drill-level" style="margin-bottom:20px;">
          ${DRILL_LEVELS.map((lvl) => `
            <button class="chip ${lvl.key === difficulty ? 'on' : ''}" data-level="${lvl.key}">
              ${lvl.label}
            </button>
          `).join('')}
        </div>

        <div style="background:var(--surface-raised); border:1px solid var(--line); border-radius:var(--radius-sm); padding:12px 16px; margin-bottom:8px;">
          <div style="display:flex; justify-content:space-between; align-items:center;">
            <span style="font-size:13px; color:var(--muted);">Estimated Duration:</span>
            <span style="font-size:14px; font-weight:700; color:var(--ink);">~${estMinutes} minutes</span>
          </div>
          <div style="font-size:12px; color:var(--muted); margin-top:4px;">
            Target pace: ~70-90s per question. Detailed explanations and micro-lessons available after every answer.
          </div>
        </div>
      </div>
    </div>`;

  const skillSelect = document.getElementById('drill-skill-select');
  if (skillSelect) {
    skillSelect.onchange = () => {
      showTopicSetup(topic, size, difficulty, skillSelect.value);
    };
  }
  document.querySelectorAll('#drill-size .chip').forEach((chip) => {
    chip.onclick = () => showTopicSetup(topic, Number(chip.dataset.size), difficulty, skill);
  });
  document.querySelectorAll('#drill-level .chip').forEach((chip) => {
    chip.onclick = () => showTopicSetup(topic, size, chip.dataset.level, skill);
  });

  setActions([
    {
      label: `Start practice · ${size} questions →`,
      variant: 'primary',
      onClick: () => startDrill(topic, size, difficulty, skill),
    },
    { label: 'Back to topics', onClick: showTopics },
  ]);
}

async function startDrill(topic, size, difficulty, skill = '') {
  setActiveNav('running');
  const query = new URLSearchParams({ topic, count: String(size) });
  if (difficulty && difficulty !== 'any') query.set('difficulty', difficulty);
  if (skill) query.set('skill', skill);
  
  const data = await api(`/api/practice?${query.toString()}`);
  if (!data.questions || !data.questions.length) {
    app.innerHTML = html`
      <div class="app-inner">
        <div class="card">
          <h2>No matching questions found</h2>
          <p class="muted">No questions available for ${topic}${skill ? ` (${skill.replace(/_/g, ' ')})` : ''} at the selected difficulty.</p>
        </div>
      </div>`;
    return setActions([{ label: 'Change filters', variant: 'primary', onClick: () => showTopicSetup(topic, size, difficulty, skill) }]);
  }
  
  state.session = {
    topic,
    difficulty,
    skill,
    questions: data.questions,
    index: 0,
    correct: 0,
    results: [],
  };
  headerMeta.textContent = 'Topic Drill';
  renderSessionQuestion();
}

function renderSessionQuestion() {
  const session = state.session;
  const question = session.questions[session.index];
  const note = `${session.correct} correct so far`;
  renderQuestion(question, {
    title: session.topic,
    reason: `Topic drill · ${note}${session.difficulty === 'any' ? '' : ` · ${session.difficulty}`}${session.skill ? ` · ${session.skill.replace(/_/g, ' ')}` : ''}`,
    progress: { index: session.index, total: session.questions.length },
  });
}

function recordSessionAnswer(question, outcome) {
  const session = state.session;
  if (!session) return;
  const current = session.questions[session.index];
  if (!current || current.id !== question.id) return;
  session.results.push({
    question: question.question,
    skill: question.skill,
    correct: Boolean(outcome.correct),
    chosen: outcome.chosen ?? null,
    correctAnswer: outcome.correctAnswer,
  });
  if (outcome.correct) session.correct += 1;
}

function advanceSession() {
  const session = state.session;
  session.index += 1;
  if (session.index >= session.questions.length) return showDrillSummary();
  renderSessionQuestion();
}

function showDrillSummary() {
  setActiveNav('practice');
  const session = state.session;
  const answered = session.results.length;
  const total = session.questions.length;
  const accuracyPct = pct(answered ? session.correct / answered : 0);

  headerMeta.textContent = `${session.correct} / ${answered} correct`;
  app.innerHTML = html`
    <div class="app-inner">
      <!-- CELEBRATORY SUMMARY CARD (DARK THEME) -->
      <div class="card feedback-card-correct" style="text-align:center; padding:28px 24px; margin-bottom:16px;">
        <div style="font-size:32px; margin-bottom:6px; color:var(--success);">✓</div>
        <h2 style="color:var(--ink); font-size:22px; font-weight:800; margin:0 0 4px;">Practice session complete!</h2>
        <p class="muted" style="color:#A7F3D0; margin:0 0 16px; font-size:15px;">
          ${session.correct} of ${answered} correct (<b>${accuracyPct} accuracy</b>) · ${session.topic}
        </p>

        <div style="display:flex; gap:10px; justify-content:center; flex-wrap:wrap;">
          <button class="primary" style="width:auto; margin:0; padding:10px 20px;" onclick="startDrill('${session.topic}', ${total}, '${session.difficulty}', '${session.skill || ''}')">
            Drill this topic again →
          </button>
          <button class="ghost" style="width:auto; margin:0; border:1px solid var(--line-light);" onclick="showTopics()">
            Choose another topic
          </button>
          <button class="ghost" style="width:auto; margin:0; border:1px solid var(--line-light);" onclick="showProgress()">
            Review progress
          </button>
        </div>
      </div>

      <!-- QUESTION BY QUESTION BREAKDOWN -->
      <div class="card">
        <h2 style="font-size:18px; margin:0 0 12px;">Question Breakdown</h2>
        ${session.results.length === 0
          ? '<p class="muted">No questions answered.</p>'
          : session.results.map((entry, index) => html`
            <div class="block" style="padding-top:12px; margin-top:12px;">
              <div class="row" style="margin-bottom:4px;">
                <b style="color:${entry.correct ? 'var(--success)' : 'var(--error)'}; font-size:14.5px;">
                  ${index + 1}. ${entry.correct ? '✓ Correct' : '✕ Mistake'}
                </b>
                <span class="muted" style="font-size:12px;">${entry.skill.replace(/_/g, ' ')}</span>
              </div>
              <div style="font-size:13.5px; color:var(--ink); margin-bottom:4px;">
                ${entry.question.length > 110 ? `${entry.question.slice(0, 110)}…` : entry.question}
              </div>
              ${entry.correct ? '' : html`
                <div class="meta muted" style="color:#F87171; font-size:12.5px;">
                  You chose: ${entry.chosen ?? 'Nothing'} · Correct answer: <b>${entry.correctAnswer}</b>
                </div>
              `}
            </div>`).join('')}
      </div>
    </div>`;

  setActions([
    { label: 'Drill topic again →', variant: 'primary', onClick: () => startDrill(session.topic, total, session.difficulty, session.skill || '') },
    { label: 'Back to topics', onClick: showTopics },
  ]);
  state.session = null;
}

"""

    content = content[:topics_start] + new_practice + content[mocks_start:]

    # 6. Replace feedback screens to be pure dark theme
    old_correct = """function showCorrect(outcome, question) {
  app.innerHTML = html`
    <div class="card" style="border-color: #A7F3D0; background: #ECFDF5;">
      <div class="row">
        <h2 style="color: #065F46; margin:0;">✓ Correct</h2>
        <span class="pill strong">${pct(outcome.masteryDelta.skill.after.score)} Mastery</span>
      </div>
      <p class="muted" style="color:#047857; margin-top:4px;">Great job on “${outcome.masteryDelta.skill.key.replace(/_/g, ' ')}”.</p>
      <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
      <div class="label" style="color:#047857;">Why it's correct</div>
      <p style="color:#065F46; font-size:14.5px;">${outcome.feedback.correctReasoning}</p>
    </div>`;
  setActions([{ label: nextStepLabel(), variant: 'primary', onClick: nextPracticeStep }]);
}"""

    new_correct = """function showCorrect(outcome, question) {
  app.innerHTML = html`
    <div class="app-inner">
      <div class="card feedback-card-correct">
        <div class="row">
          <h2 style="color: var(--success); margin:0;">✓ Correct</h2>
          <span class="pill strong">${pct(outcome.masteryDelta.skill.after.score)} Mastery</span>
        </div>
        <p class="muted" style="color:#A7F3D0; margin-top:4px;">Great job on “${outcome.masteryDelta.skill.key.replace(/_/g, ' ')}”.</p>
        <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
        <div class="label" style="color:var(--success);">Why it's correct</div>
        <p style="color:var(--ink); font-size:14.5px;">${outcome.feedback.correctReasoning}</p>
      </div>
    </div>`;
  setActions([{ label: nextStepLabel(), variant: 'primary', onClick: nextPracticeStep }]);
}"""
    if old_correct in content:
        content = content.replace(old_correct, new_correct)

    old_feedback = """function showFeedback(outcome, question) {
  const pattern = outcome.feedback.likelyMistakePattern;
  const delta = outcome.masteryDelta.skill;
  app.innerHTML = html`
    <div class="card" style="border-color: #FCA5A5; background: #FEF2F2;">
      <div class="row">
        <h2 style="color: #991B1B; margin:0;">Not quite</h2>
        <span class="pill weak">${pct(delta.after.score)} Mastery</span>
      </div>
      <p class="muted" style="color:#7F1D1D; margin-top:4px;">Let's learn from this mistake and fix the concept.</p>
      <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
    </div>
    
    <div class="card">
      <h2>Step-by-step explanation</h2>
      <div class="label">Correct reasoning</div>
      <p>${outcome.feedback.correctReasoning}</p>
      <div class="label">Why your answer was wrong</div>
      <p>${outcome.feedback.whyYourAnswerIsWrong}</p>
      <div class="label">Core concept</div>
      <p>${outcome.feedback.concept}</p>
    </div>
    
    <div class="card">
      <h2>Mistake breakdown</h2>
      <p style="margin:4px 0;">${statusPill('developing', pattern.label)}</p>
      <p class="muted">${pattern.reason}</p>
      ${pattern.designedTrap ? `<div class="label">Common trap</div><p>${pattern.designedTrap}</p>` : ''}
      <div class="label">How to avoid it</div>
      <p>${outcome.feedback.howToAvoid}</p>
    </div>`;"""

    new_feedback = """function showFeedback(outcome, question) {
  const pattern = outcome.feedback.likelyMistakePattern;
  const delta = outcome.masteryDelta.skill;
  app.innerHTML = html`
    <div class="app-inner">
      <div class="card feedback-card-wrong">
        <div class="row">
          <h2 style="color: #F87171; margin:0;">Not quite</h2>
          <span class="pill weak">${pct(delta.after.score)} Mastery</span>
        </div>
        <p class="muted" style="color:#FCA5A5; margin-top:4px;">Let's learn from this mistake and fix the concept.</p>
        <div id="options" class="option-card-list" style="margin-top:12px;">${optionStates(question, outcome)}</div>
      </div>
      
      <div class="card">
        <h2>Step-by-step explanation</h2>
        <div class="label">Correct reasoning</div>
        <p>${outcome.feedback.correctReasoning}</p>
        <div class="label">Why your answer was wrong</div>
        <p>${outcome.feedback.whyYourAnswerIsWrong}</p>
        <div class="label">Core concept</div>
        <p>${outcome.feedback.concept}</p>
      </div>
      
      <div class="card">
        <h2>Mistake breakdown</h2>
        <p style="margin:4px 0;">${statusPill('developing', pattern.label)}</p>
        <p class="muted">${pattern.reason}</p>
        ${pattern.designedTrap ? `<div class="label">Common trap</div><p>${pattern.designedTrap}</p>` : ''}
        <div class="label">How to avoid it</div>
        <p>${outcome.feedback.howToAvoid}</p>
      </div>
    </div>`;"""
    if old_feedback in content:
        content = content.replace(old_feedback, new_feedback)

    old_twin = """function showTwinResult(outcome) {
  const result = outcome.twinResult;
  const delta = outcome.masteryDelta.skill;
  app.innerHTML = html`
    <div class="card" style="border-color: ${result.correct ? '#A7F3D0' : '#FDE68A'}; background: ${result.correct ? '#ECFDF5' : '#FFFBEB'};">
      <h2 style="color: ${result.correct ? '#065F46' : '#92400E'};">${result.correct ? '✓ Concept fixed!' : 'Still shaky'}</h2>
      <p style="color: ${result.correct ? '#047857' : '#78350F'};">${result.message}</p>
      <div class="label">Updated Mastery: ${delta.key.replace(/_/g, ' ')}</div>
      <p class="muted">${pct(delta.before.score)} → <b>${pct(delta.after.score)}</b> · ${delta.after.statusLabel}</p>
      <div class="label">Reasoning</div><p>${outcome.feedback.correctReasoning}</p>
    </div>`;"""

    new_twin = """function showTwinResult(outcome) {
  const result = outcome.twinResult;
  const delta = outcome.masteryDelta.skill;
  const cardClass = result.correct ? 'feedback-card-correct' : 'feedback-card-warning';
  app.innerHTML = html`
    <div class="app-inner">
      <div class="card ${cardClass}">
        <h2 style="color: ${result.correct ? 'var(--success)' : 'var(--warning)'}; margin:0 0 4px;">
          ${result.correct ? '✓ Concept fixed!' : 'Still shaky'}
        </h2>
        <p style="color: var(--ink); margin:0 0 12px;">${result.message}</p>
        <div class="label">Updated Mastery: ${delta.key.replace(/_/g, ' ')}</div>
        <p class="muted">${pct(delta.before.score)} → <b>${pct(delta.after.score)}</b> · ${delta.after.statusLabel}</p>
        <div class="label">Reasoning</div><p>${outcome.feedback.correctReasoning}</p>
      </div>
    </div>`;"""
    if old_twin in content:
        content = content.replace(old_twin, new_twin)

    # 7. Update loadHome to set active nav and dark draft card
    old_home_draft = """    ${draft ? html`
      <div class="card" style="border-color: #FCD34D; background: #FFFBEB;">
        <div class="row">
          <b>Mock in progress · ${draft.title}</b>
          <span class="${draft.expired ? 'note-error' : 'muted'}">${draft.expired
            ? 'time ran out'
            : `${clockLabel(draft.secondsLeft)} left`}</span>
        </div>
        <div class="meta muted">${draft.answered} of ${draft.total} answered · ${draft.expired
          ? 'the hour is over — submit what you have or drop it'
          : 'the clock kept running while you were away'}</div>
        <div class="row" style="margin-top:10px; gap:8px;">
          <button class="primary" style="margin:0;" onclick="startMock('${draft.paperId}')">
            ${draft.expired ? 'Finish it now' : 'Resume mock'}
          </button>
          <button class="ghost" style="margin:0; width:auto;" onclick="discardMockDraft('${draft.paperId}', loadHome)">Discard</button>
        </div>
      </div>` : ''}"""

    new_home_draft = """    ${draft ? html`
      <div class="card feedback-card-warning" style="margin-bottom:16px;">
        <div class="row">
          <b style="color:var(--warning);">Mock in progress · ${draft.title}</b>
          <span class="${draft.expired ? 'note-error' : 'muted'}">${draft.expired
            ? 'time ran out'
            : `${clockLabel(draft.secondsLeft)} left`}</span>
        </div>
        <div class="meta muted" style="color:#FBBF24;">${draft.answered} of ${draft.total} answered · ${draft.expired
          ? 'the hour is over — submit what you have or drop it'
          : 'the clock kept running while you were away'}</div>
        <div class="row" style="margin-top:10px; gap:8px;">
          <button class="primary" style="margin:0;" onclick="startMock('${draft.paperId}')">
            ${draft.expired ? 'Finish it now' : 'Resume mock'}
          </button>
          <button class="ghost" style="margin:0; width:auto; border:1px solid rgba(245, 158, 11, 0.4);" onclick="discardMockDraft('${draft.paperId}', loadHome)">Discard</button>
        </div>
      </div>` : ''}"""
    if old_home_draft in content:
        content = content.replace(old_home_draft, new_home_draft)

    # In loadHome: add setActiveNav('home')
    old_home_start = """async function loadHome() {
  state.retry = loadHome;
  const data = await api('/api/state');
  remember(data);
  if (data.stage === 'landing') return showLanding();
  if (data.stage === 'onboarding') return showOnboarding();"""

    new_home_start = """async function loadHome() {
  state.retry = loadHome;
  const data = await api('/api/state');
  remember(data);
  if (data.stage === 'landing') return showLanding();
  if (data.stage === 'onboarding') return showOnboarding();
  setActiveNav('home');"""

    if old_home_start in content:
        content = content.replace(old_home_start, new_home_start)

    # In showMocks: add setActiveNav('mocks')
    if "async function showMocks() {" in content and "setActiveNav('mocks');" not in content:
        content = content.replace("async function showMocks() {", "async function showMocks() {\n  setActiveNav('mocks');")

    # In showProgress: add setActiveNav('progress')
    if "async function showProgress() {" in content and "setActiveNav('progress');" not in content:
        content = content.replace("async function showProgress() {", "async function showProgress() {\n  setActiveNav('progress');")

    # In showRoadmap: add setActiveNav('roadmap')
    if "async function showRoadmap() {" in content and "setActiveNav('roadmap');" not in content:
        content = content.replace("async function showRoadmap() {", "async function showRoadmap() {\n  setActiveNav('roadmap');")

    # In showAccount: add setActiveNav('account')
    if "async function showAccount() {" in content and "setActiveNav('account');" not in content:
        content = content.replace("async function showAccount() {", "async function showAccount() {\n  setActiveNav('account');")

    with open(INDEX_PATH, "w", encoding="utf-8") as f:
        f.write(content)
    print("Build succeeded! Wrote updated index.html.")

if __name__ == "__main__":
    build()
