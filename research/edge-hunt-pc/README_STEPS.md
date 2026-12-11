# Mosaic data fetch: step by step (Windows)

You do not need to know any coding. You will install one free program, copy two files,
type one line into a black window, wait, and then zip one folder.

The script only downloads public data (stock prices from Yahoo, filings from the SEC).
It asks for no password, no account, and sends nothing about you.

---

## Part 1: Install Python (one time only)

1. Open your web browser (Edge or Chrome).
2. Go to the address **python.org/downloads** and press Enter.
3. Click the big yellow button **Download Python 3.x.x** (any 3.x version is fine).
4. Open the file it downloaded (usually at the bottom of the browser, or in your Downloads folder).
5. **Important:** on the first installer screen, tick the box at the bottom that says
   **Add python.exe to PATH**. It must be ticked before you continue.
6. Click **Install Now**.
7. When it says Setup was successful, click **Close**.

If you forgot the PATH box: run the installer again, choose **Modify** or **Uninstall**, and
reinstall with the box ticked. Without it, step 4 of Part 3 will fail with
"python is not recognized".

---

## Part 2: Make the folder and put the files in it

1. On your Desktop, right-click an empty spot.
2. Click **New**, then **Folder**.
3. Type the name **mosaic_fetch** and press Enter.
4. Open the folder you received (the **pc** folder). You will see three files:
   - `mosaic_pc_fetch.py`
   - `universe_1500.json`
   - `README_STEPS.md` (this file, you do not need to copy it)
5. Select **mosaic_pc_fetch.py** and **universe_1500.json**. Right-click one of them, click **Copy**.
6. Open **Desktop**, then **mosaic_fetch**. Right-click an empty spot inside it and click **Paste**.

Make sure the folder **Desktop\mosaic_fetch** now shows both files. Do not rename them.

---

## Part 3: Run the script

1. Open the **mosaic_fetch** folder on your Desktop (double-click it).
2. Click once in the grey address bar at the top of the window. The path is highlighted.
3. Type **cmd** and press Enter. A black window called Command Prompt opens, already
   pointing at the mosaic_fetch folder.
4. Type this exactly and press Enter:

   ```
   python mosaic_pc_fetch.py
   ```

   This downloads step 1: daily prices for about 1,500 stocks plus SPY and QQQ, from 2005 to today.

5. Lines of text will scroll by. Each one looks like `[37/1502] ABC: ok (5123 rows)`.
   That is progress. Leave the window open.
6. When you see a line that says **All done**, step 1 is finished. The window can be closed.

**Expected runtime for step 1:** about 15 to 30 minutes. The script waits between requests on
purpose, so do not speed it up.

### Optional: step 2, insider purchases from SEC filings

Only do this if you were asked to. It is much slower than step 1.

In the same black window, type this and press Enter:

```
python mosaic_pc_fetch.py --form4
```

This runs step 1 again (it skips what is already done) and then step 2.
To run only step 2 later, type:

```
python mosaic_pc_fetch.py --form4-only
```

**Expected runtime for step 2:** the first part (the list of filings) takes about 30 to 90 minutes.
The second part downloads one SEC file for every insider filing since 2010. That is a very large
number of files, so expect **several days**. Leave the PC on and awake (turn off sleep in
Settings, Power). The script saves its progress as it goes.

### Stopping and restarting

- To stop at any time: click inside the black window and press **Ctrl + C**.
- To continue: type the same command again and press Enter. Finished tickers and filings are
  skipped, so nothing is lost and nothing is downloaded twice.

---

## Part 4: Where the results are

Everything is saved inside **Desktop\mosaic_fetch\out**:

| Folder or file | What it is |
|---|---|
| `out\prices\` | One CSV file per stock (for example `AAPL.csv`). Columns: date, open, high, low, close, adjclose, volume. |
| `out\prices\_no_data.txt` | Tickers Yahoo had no history for. |
| `out\form4\insider_P.csv` | Insider open-market purchases (only if you ran step 2). |
| `out\logs\run_log.txt` | Everything the script printed, with times. Useful if something went wrong. |
| `out\logs\price_errors.txt` | Tickers that still failed after retries. Run the script again to try them. |

---

## Part 5: Zip the output

1. Open **Desktop\mosaic_fetch**.
2. Right-click the **out** folder.
3. Click **Send to**, then **Compressed (zipped) folder**.
4. Windows creates **out.zip** next to it. Rename it if you like (for example `mosaic_out.zip`).
5. Send that zip file as requested.

The zip contains only downloaded market data and logs. It contains no passwords and no
personal details.

---

## If something goes wrong

| What you see | What to do |
|---|---|
| `python is not recognized` | Reinstall Python with **Add python.exe to PATH** ticked (Part 1). |
| `Cannot find universe_1500.json` | Copy that file into the mosaic_fetch folder (Part 2), then run again. |
| Many lines say `error` | The internet connection may be slow or blocked. Wait ten minutes, then run the same command again. |
| A line says `STOPPED` | Run the same command again later. Nothing is lost. |
| The window closes by itself | Open Command Prompt as in Part 3, step 3, and run the command again. Read `out\logs\run_log.txt` for the last messages. |
