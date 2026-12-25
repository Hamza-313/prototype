# Performance Benchmark — 10,000 x 20 Dataset

SRS target dataset size: **10,000 rows x 20 columns** (messy data:
missing cells, duplicates, inconsistent text, invalid emails).

| Stage | Seconds |
| --- | --- |
| load csv | 0.055 |
| profile and assess | 2.461 |
| cleaning preview | 0.941 |
| apply cleaning | 0.880 |
| export cleaned csv | 0.079 |
| **Total** | **4.416** |

- Peak memory during the run: **191.9 MB**
- Quality score: 91.35 before cleaning ->
  100.0 after applying all recommendations
- Rows after cleaning: 9,950

The full pipeline (load, assess, preview, clean, export) completes in a few
seconds at the SRS target size, so the app stays responsive for interactive
use. Reproduce with `python -m evaluation.benchmark` (timings vary by machine).
