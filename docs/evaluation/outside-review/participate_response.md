# Participant P3: replies

Asynchronous text interview, 17 December 2026. Interviewer: wonlin91. Verbatim, in Chinese, as received.
See [README.md](README.md) for the method and status.

P3 is a new participant, not CP1 interviewee B. The message sent to P3 was the one drafted for interviewee B,
which thanked them for an earlier interview and described B's scenario.

## Consent

> (1) 用代號寫進課程報告：可以！ (2) 匿名紀錄放在公開的 GitHub repo 上：可以！



### Part 1: the past incident

**1. 可以再簡單講一次當時的情況嗎？是哪裡改了、你那時是改的人還是負責下游計算的人？**

> 我們是一個 3 人的研究 pipeline，我當時是改的人，主要負責候選框（bounding box / proposal）的排序和共享的前處理。那次是因為我想整理前處理邏輯，改完自己看覺得沒問題就直接推上去了，結果其他組員在接這些輸出的時候，他的分數陣列跟我的候選框順序（index）直接對不上。

**2. 當時是怎麼發現對不上的？從改動到發現大概隔了多久，處理又花了多久？**

> 最麻煩的是這種錯完全沒有 error，陣列長度也都一樣，只是最後選錯物件。是最後把結果視覺化後覺得很怪，搞了快一天從頭 run 一次 workflow 才找到。而且類似問題在整合期間還蠻常出現的。

### Part 2: the tool

**3. 看完之後，你覺得這個改動有沒有問題？會影響到哪段程式、哪個人？你是從頁面哪裡看出來的？**

> 如果是以前我們開 PR，我自己改完前處理只會看自己負責的那幾行「好像沒錯」，不太會想到其他組員會不會被連帶影響到。 透過你們工具的主動通知和 AI 總結，我就能在 PR 頁面直接看到「這段前處理或排序邏輯的改動，可能會影響到哪個下游模組／哪個人」，不用靠我自己憑印象去猜。

**4. 如果上次那件事有這個工具，你覺得會比較早發現嗎？還是一樣要等結果錯了才知道？為什麼？**

> 我覺得會比較早發現，畢竟 card 直接秀出來可能影響到的模組可以直接去做確認，不會拖到整個 pipeline 跑完。尤其是執行上不會報 error 但會影響到最後結果的改動。

**5. 有沒有哪裡你覺得沒幫上忙，或看不懂的？**

> 整體來說應該沒有，是個設計簡單但確實有幫助的小工具。但就是頻繁發 PR 時可能會有點吵因為會一直跳通知而已。

