# Outside review results / 組外審查結果

Two outside reviewers (S1, S2), two rounds each. See [README.md](README.md) for the method.

兩位組外審查者（S1、S2）各完成兩輪。方法見 [README.md](README.md)。

## Summary / 摘要

| Condition / 條件 | Decisions / 判斷數 | Request changes / 要求修改 |
|---|---|---|
| Rule-based card / 有規則卡 | 2 | 2 |
| Plain PR / 無卡 | 2 | 2 |

All four decisions requested changes. The comparison cannot establish that the card improves
detection.

四次判斷都要求修改，無法據此判定卡片能提高辨識率。

## Decisions and reasons / 判斷與理由

| Round / 輪次 | Reviewer / 代號 | Condition / 條件 | Decision / 判斷 | Reason / 理由 | Submitted to GitHub / 正式審查 |
|---|---|---|---|---|---|
| 1 | S1 | Plain PR / 無卡 | Request changes / 要求修改 | The crop ignored the box origin. Boxes of the same size could read the same pixels, so the score could not tell the objects apart. / 讀取像素時漏加框的起點，同尺寸的框會讀到相同內容，評分無法區分物件。 | Request changes / 要求修改 |
| 1 | S2 | Rule-based card / 有規則卡 | Request changes / 要求修改 | Local coordinates were used on the original image, so every crop sampled from the upper left and could select the wrong object. The card helped locate a downstream caller. / 各框都從原圖左上角取樣，可能選錯物件。透過卡片辨認下游呼叫者。 | Request changes / 要求修改 |
| 2 | S1 | Rule-based card / 有規則卡 | Request changes / 要求修改 | If the candidate boxes are rescaled but the query is not, the wrong object can be selected. HTTP 403 on related files prevented checking the formula. / 若只有候選框縮放、查詢值未同步調整，就可能選錯物件。讀取相關檔案遇到 HTTP 403，未能核實公式。 | Request changes / 要求修改 |
| 2 | S2 | Plain PR / 無卡 | Request changes / 要求修改 | After reading the scoring code, confirmed that candidates and query use different scales, so a bright region could be selected incorrectly. / 查閱評分程式後，確認候選框與查詢值尺度不同，可能選到最亮的框。 | Not submitted (confirmed privately after the PR closed) / 未送出（PR 關閉後私下確認） |

Reasons are summarised from each reviewer's final decision. They are not verbatim quotes.

理由為依各審查者最終判斷整理的摘要，非逐字引述。
