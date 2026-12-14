# ChangeSignal 組員角色扮演試用紀錄

> 評估報告 E4。組內角色扮演，**不算使用者測試**：只用一個帳號，沒有負責人審查，也沒有訪談。

2026-11-29（台北時間）｜兩次 GitHub Actions 實跑

兩次試用中，ChangeSignal 都邀請 `wonlin91` 審查並將 `changesignal/owner-ack` 設為 `pending`。GitHub 在兩次 Action 完成後仍回報 `mergeable: true`、`mergeable_state: unstable`。兩張影響卡都提醒分數可能配到錯的框，本機執行確認範例確實從 `cup` 誤選成 `book`，兩次的三項既有測試都通過。

## 試用設定

使用 `changesignal-demo` 的 `main`（`322927f9566e9204d517e7a9d802108a8851b6de`），以可用的 `LiLOUIS0803` 帳號扮演作者。兩個 PR 以相同程式改動在 `crop_regions` 跳過任何一邊小於 32 像素的框，並在 `pipeline/candidates.py` 的 docstring 補上一句，說明候選框仍可能包含小框。因為作者本身負責 `preprocess` 和 `scoring`，這筆 `candidates.py` 文件修改用來觸發另一位組員 `wonlin91` 的簽核。兩次分別提供修改理由及留空 PR 說明。這兩次是組內角色扮演，未收集受測者訪談或負責人實際核准。各 PR 均已關閉，未嘗試合併。 [模組負責人設定](https://github.com/LiLOUIS0803/changesignal-demo/blob/322927f9566e9204d517e7a9d802108a8851b6de/.changesignal/modules.yml)

## 兩次觀察

| 觀察 | 第一次 | 第二次 |
|---|---|---|
| PR 說明 | 說明小框會讓相似度分數不穩 | 留空 |
| PR 開出時間 | 02:00:22 | 02:00:26 |
| PR 開出到影響卡出現 | 42 秒 | 34 秒 |
| 卡片的理由提示 | 已寫在 PR 說明中 | 請作者補上理由 |
| 最終簽核狀態 | `pending`，等待 `@wonlin91` | `pending`，等待 `@wonlin91` |
| GitHub 合併狀態（關閉前） | `mergeable: true`、`unstable` | `mergeable: true`、`unstable` |
| 本機程式結果 | `book`，三項測試全通過 | `book`，三項測試全通過 |
| GitHub 紀錄 | [PR #4](https://github.com/LiLOUIS0803/changesignal-demo/pull/4) · [影響卡](https://github.com/LiLOUIS0803/changesignal-demo/pull/4#issuecomment-7243464010) · [ChangeSignal Action](https://github.com/LiLOUIS0803/changesignal-demo/actions/runs/46173471350) · [CI](https://github.com/LiLOUIS0803/changesignal-demo/actions/runs/46173471452) | [PR #5](https://github.com/LiLOUIS0803/changesignal-demo/pull/5) · [影響卡](https://github.com/LiLOUIS0803/changesignal-demo/pull/5#issuecomment-7243463153) · [ChangeSignal Action](https://github.com/LiLOUIS0803/changesignal-demo/actions/runs/46173478900) · [CI](https://github.com/LiLOUIS0803/changesignal-demo/actions/runs/46173478910) |

## 簽核狀態與合併限制

ChangeSignal 完成執行後，兩次都顯示 `Waiting for sign-off: @wonlin91`，兩個 PR 的受邀審查者也確實列出 `wonlin91`。GitHub 的 `main` 分支資訊顯示分支受保護，但回傳的必要狀態檢查清單是空的。實際觀察到的是待簽核狀態，GitHub 並未將這兩個 PR 標成 `blocked`。 [main 分支資訊](https://api.github.com/repos/LiLOUIS0803/changesignal-demo/branches/main) · [PR #4 狀態紀錄](https://api.github.com/repos/LiLOUIS0803/changesignal-demo/commits/bf336fcb5aa747b5ef89a428fd5edafc5b19d971/statuses) · [PR #5 狀態紀錄](https://api.github.com/repos/LiLOUIS0803/changesignal-demo/commits/fe8f101d44717c750339082ace44d3f9bee33b33/statuses)

## 隱藏問題與驗證

兩張影響卡都說明 `crop_regions` 可能回傳較少的裁切結果，提醒下游若按位置配對，分數會靜默套到錯的框。兩張卡都把風險列在 `candidates` 下，沒有指出實際配對位置 `scoring.py` 的 `zip(boxes, scores)`。這一步是角色扮演時透過讀程式和跑 `python run.py` 確認的。原版選到 `(120, 10, 156, 50) -> cup`，兩次改版都選到 `(40, 10, 80, 50) -> book`，程式仍正常結束。 [實際配對程式碼](https://github.com/LiLOUIS0803/changesignal-demo/blob/322927f9566e9204d517e7a9d802108a8851b6de/pipeline/scoring.py#L16-L21)

另外用只有一個 20×20 候選框的輸入測試，兩個版本的 `select_best` 都發生 `ValueError: max() iterable argument is empty`。兩張卡都沒有提及這個邊界情境。以負責人角度，兩次的判斷都是要求修改，具體原因是過濾後的分數必須維持與原候選框的對應，並處理所有候選框遭過濾的情況。這項判斷記於此處，未送出 GitHub review。
