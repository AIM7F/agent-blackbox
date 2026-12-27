# Agent Blackbox 缺陷覆核 · 2026-12-27

**優先使用經修正的 Windows x64 試用版。** 兩次內部建置的版本號同為 0.1.0。請依檔案摘要區分。[新安裝程式](acceptance-results/windows-audit-package.json)的 SHA-256 以 `e1520897` 開頭，免安裝 ZIP 以 `fc853e22` 開頭。原先以 `0907a444` 開頭的安裝程式留作歷史比對。兩次建置都沒簽章或公開發行。

## 先保護手上的資料

- **舊摘要及匯出檔案。** 分享前先逐項閱讀。舊版可能沒有遮住帶標點的敏感值。更新不會回寫先前匯出的內容或刪除歷史。測試使用人造資料，沒有證據顯示任何真實帳號資料已外洩。
- **復原檔案。** 先在時間線檢查預覽。資料庫出錯請保留記錄庫，另選可讀版本。若比較時發現檔名衝突，選「另存為新工程副本」，核對後只取回需要的檔案。不要為了讓比較通過而刪掉現有目錄。
- **工程接力。** 交接 JSON 匯入只增加一條未核實備註。它不會載入原工程、還原完整對話或自動執行指令。帳號或負責人異動後，重新核對再分派。

## 查到什麼，怎樣修正

原始基準為 `57c8240`。下表連到修正版程式碼。已復現的缺陷與外部工具限制分開列示。

| 風險與觸發條件 | 修正和驗證 |
| --- | --- |
| 未加引號的密碼包含 &、分號等，開頭或後半段可能留在交接文字。已以合成字串重現。 | [敏感資訊處理](../blackbox/privacy.py)分別判斷一般文字、網址與相鄰欄位。[回歸測試](../tests/test_privacy_assignments.py)涵蓋重複遮蓋、中英文匯出與重新匯入。無法保證捕捉所有自訂格式。 |
| 人工造成快照清單少一列後，仍存在的檔案可被誤列為要刪除。舊版仍要求使用者確認，測試未執行該刪除。 | [快照索引](../blackbox/vault.py)在比較、預覽、恢復和另存時檢查總數、大小、重複列、父目錄與覆蓋摘要。不一致就停止。這些檢查不能辨識每一種人為竄改。 |
| 先前保存的壓縮內容損壞後，重存相同原件顯示成功，新版次卻無法讀回。 | 重讀已通過隱私檢查的檔案後，逐一核對實際內容。只有合法原件能重建相符的資料塊。[測試](../tests/test_vault.py)包含原件不存在、低空間與操作失敗。未重讀的其他歷史資料不會自動修復。 |
| 舊檔變成同名目錄時，整份原地比較會被擋住，連無關檔案也受影響。 | **仍有限制。** 保留阻擋，改善[錯誤指引](../blackbox/messages.py)。目前須另存副本，尚未支援在原地跳過衝突子樹。 |
| 合成 Gemini 記錄中，帶會話識別的訊息可能被略過，巢狀修訂也可能混用其他會話或工程的標識。 | [Gemini 解析器](../blackbox/adapters/_gemini.py)分別核對一般訊息、控制列及每筆修訂的會話和工程。沒有連接真實 Gemini CLI。 |
| Codex 的跨輪重複要求可能被當成同一句的另一份記錄。 | [Codex 解析器](../blackbox/adapters/_codex.py)在已知輪次和角色邊界重置重複檢查。[合成回歸](../tests/test_adapters.py)確認同輪鏡像仍會合併。完全缺少輪次資訊時，仍不能可靠分辨每一句相同文字。 |
| 等待確認時任務完成、重試或已換負責人，舊確認框仍可能指向相同任務編號。 | [介面](../ui/src/collaboration.tsx)取消過期操作。[排程器](../blackbox/scheduler.py)持鎖核對嘗試次數、狀態、代理種類和環境名稱。重試、改派、接管和提交人工修改都必須匹配。 |
| A 工程保存後立即切到 B，可能在 B 看到 A 的成功提示。原有匯入提示也未說清只保存備註。 | [通知](../ui/src/main.tsx)綁定工程和當次開啟。[介面測試](acceptance-results/windows-audit-notices.json)包含同名工程、延遲完成、切走再回來和兩種語言的匯入提示。沒有因此推斷曾跨工程寫檔。 |

## 實測範圍

| 驗證 | 結果 |
| --- | --- |
| [禁網 Windows 沙箱](acceptance-results/windows-audit-guest.json) | 331 項測試全過，0 跳過，另有 14 項離線服務檢查。安裝、卸載、重裝、再開歷史通過。使用系統帳戶、工作階段 0 和指定目錄，一般使用者的互動安裝仍未驗證。 |
| [另一個沙箱中斷安裝版](acceptance-results/windows-audit-application-restart.json) | 第 3 版後強制結束練習應用，重開報告異常退出，保留原版本，成功保存第 4 版。未強制關機。 |
| [舊版升級驗證](acceptance-results/windows-audit-upgrade.json) | 兩個經核對的 ZIP 內置服務共用新建練習庫。舊版先儲存兩版。新版拒絕預覽舊版漏遮的敏感樣本，核對授權後只還原菜單。重開可讀恢復前備份。沒有測試個人資料，也不會自動清除舊庫裡的內容。 |
| [中文便攜程式](acceptance-results/windows-audit-first-use-review.json)和[雙工程](acceptance-results/windows-audit-multi.json) | 自動操作實際應用，三步保存。找回遺失菜單、保留新營業時間，重開後看得到四版。暫停與歸檔時另一工程仍在保存。測試替代了原生選擇器。 |
| [五組服務長測](performance.md) | 修正版服務在核對 474 次保存後歷史查詢超時。五組的最後一筆寫入和收尾掃描均未確認。[驗收器](../acceptance/client.py)已修正遲到回覆的辨識，應用程式本身的瓶頸尚未確定。 |
| [修正版托盤兩小時](acceptance-results/windows-audit-desktop-120-review.json) | 240 次逐次讀回。95% 延遲不超過 2.072 秒，最慢 2.149 秒。桌面多程序工作集峰值約 442 MiB。[測量範圍](performance.md)另列。 |
| [原始碼](acceptance-results/windows-audit-source.json)和[內置服務](acceptance-results/windows-audit-packed.json) | 相同後端摘要，各自通過 21 項。測試標記掃描涵蓋 13 個資料庫、4,481 行與 109 個解壓資料塊。 |
| [連續寫入](acceptance-results/windows-audit-rapid.json)和[間隔寫入](acceptance-results/windows-audit-spaced.json) | 固定時間戳與等長內容，60 次及 5 次都能讀回。每次改寫後有掃描，兩次掃描間的多次儲存仍可能合併。 |
| [狀態](acceptance-results/windows-audit-ui-states.json)、[確認](acceptance-results/windows-audit-ui-selection.json)、[恢復](acceptance-results/windows-audit-ui-recovery.json)和[通知](acceptance-results/windows-audit-notices.json) | 62 項瀏覽器介面檢查，以合成回應驗證互動。不能代表所有原生選檔、帳號、程式啟動或服務端行為。 |
| [獨立重建](acceptance-results/windows-audit-rebuild.json) | 桌面程式、應用程式檔案樹與免安裝 ZIP 逐位元一致。兩個安裝程式的雜湊不同，原因未確定。 |

第一輪核對工具沿用 16 個測試模組清單，拒絕了包含第 17 個隱私模組的新紀錄。更新後要求新模組必須在場，並重新核對同一份沙箱結果。核驗器只讀取既有紀錄，不會執行代理。詳見[驗收程序](acceptance.md)。

## 原始目標仍未完成的部分

[原始目標逐項對照](goal-review.zh-Hant.md)將修正版服務與前版桌面結果分列。修正版使用專門新建的練習工程實測了 [Codex 與反重力交接](acceptance-results/windows-audit-mixed.json)。獨立複驗起初因測試環境沒有將同目錄模組加入搜尋路徑而失敗。僅在臨時副本中加入該路徑後，原始成果未變，[5 項測試與 24 個輸入案例](acceptance-results/windows-audit-mixed-build.json)全部通過。

目前是開發和測試並行、獨立審查後確認合併的三角色流程。任意大型需求的動態分解、混合代理中斷接續、真實多帳號切換、全部按鈕的端到端驗證、Windows 重啟自啟、真人五分鐘完成安裝和首次保存，尚未全部達成或驗清。反重力單獨審查缺乏可核實的測試退出碼，建議由 Codex 負責審查。未啟動或登入 Claude Code。
