# zjjjzx-tool

A local data toolkit for Zhejiang Tutoring Information Network (<https://www.zjjjzx.com>): crawls tutoring requests and teacher resumes, scores person–job fit, and exposes the data through a Rich CLI, a Textual TUI, a local web dashboard, and terminal image rendering.

> Chinese documentation: [README.md](README.md)

## Features

- Crawls all active tutoring requests (about 80) and 22 pages of teacher resumes (about 210).
- Two-sided matching: teacher → request, or parent → teacher.
- Transparent scoring: subject, grade, location, pay, mode and freshness, with weights and notes.
- Optional LLM review for borderline matches through any OpenAI-compatible endpoint.
- Optional Baidu Maps geocoding and driving distance, cached locally.
- Terminal photo rendering with Unicode half-blocks; browser gallery and local image proxy.
- SQLite storage with incremental updates and first/last-seen tracking.

## Install

```bash
./install.sh
cp config.example.json config.json
.venv/bin/zjjjzx fetch
```

## Commands

```bash
zjjjzx fetch [--jobs-only] [--full] [--city 杭州市]
zjjjzx list [--city] [--subject] [--min-hourly] [--tag]
zjjjzx show <id> [--open] [--map]
zjjjzx teachers | teacher <id> | photo <id> [--open] | gallery [--open]
zjjjzx match [--role teacher|parent] [--min-score] [--llm]
zjjjzx explain <id>
zjjjzx serve [--port 7710] [--open]
zjjjzx tui
zjjjzx report [--open]
zjjjzx watch [--interval 30]
```

## Scope

Only public list pages are requested, serially with a 0.8 s delay. Contact details are not crawled. Data is for personal tutoring/job-search reference only.

## License

MIT
