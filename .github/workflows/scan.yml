name: BourseYar Scan

on:
  schedule:
    - cron: "40 18 * * 6,0,1,2,3"   # 22:10 تهران (UTC+3:30)، شنبه تا چهارشنبه
  workflow_dispatch:

permissions:
  contents: write

jobs:
  scan:
    runs-on: ubuntu-latest
    timeout-minutes: 45
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.11"
      - run: pip install requests
      - run: python bourseyar_v7.py
        env:
          BALE_TOKEN: ${{ secrets.BALE_TOKEN }}
          BALE_CHAT_ID: ${{ secrets.BALE_CHAT_ID }}
      - name: Save state
        run: |
          git config user.name "bourseyar-bot"
          git config user.email "bot@users.noreply.github.com"
          git add state
          git diff --cached --quiet || (git commit -m "state update" && git push)
