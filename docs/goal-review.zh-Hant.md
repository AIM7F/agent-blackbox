# Agent Blackbox 原始目標驗收對照

## 0.1.4 本機預覽 · 2026-12-27

[圖解入門](start.html) · [本版交付](release-notes-0.1.4.md) · [離線驗收頁](verification-0.1.4.html) · [詳細結果](acceptance-results.md)

| 原始要求 | 觀察到的結果 | 仍須驗證 |
| --- | --- | --- |
| 新手三步開始 | [中文視窗](acceptance-results/windows-move-first-use.json)三個主要操作，首版 6.981 秒。直接瀏覽兩個檔案，復原誤刪的菜單後保留新營業時間。 | 程式代選路徑，未計入下載、安裝、閱讀和真人操作。五分鐘目標仍需真人試用。 |
| 1、2、5、6　真實代理與中斷後接手 | [本版佇列](acceptance-results/windows-move-queue.json)在獨立工作目錄中測試並行、中斷、接手和整合，工作者均為合成程序。[舊版真實合作](acceptance-results/windows-audit-mixed.json)及[舊版中斷失敗](acceptance-results/windows-audit-mixed-interruption.json)分別保留。 | 仍須本版兩個真實代理完成同一項開發、故障後接手、獨立審查、整合和實測。尚未完成這項硬性驗收。 |
| 3、4、7　中斷、備份與復原 | [應用中斷](acceptance-results/windows-move-restart-review.json)後讀回歷史並存第四版。[100 次原始碼中斷](acceptance-results/windows-move-interruption-source.json)、[60 次隨包服務中斷](acceptance-results/windows-move-packaged-crashes.json)、[87 項定點及衝突檢查](acceptance-results/windows-move-publications.json)、[另 12 次復原中斷](acceptance-results/windows-move-stress.json)及[舊庫升級](acceptance-results/windows-move-upgrade.json)各有記錄。 | 未對實體主機斷電或重開，登入自動啟動尚待實機驗證。 |
| 8、9　多工程、隔離、斷網 | [兩個離線沙箱](acceptance-results/windows-move-two-guests.json)各有同名專案和獨立記錄，確認匯入後接收端只新增一則待核對的備註。另有[合成帳號邊界](acceptance-results/windows-move-boundaries.json)。 | 非真實多帳號或兩部實體電腦。同一設定資料夾中切換帳號無法自動辨識。 |
| 10　長時間記錄與空間 | 5,001 個檔案連續一小時核對 221 次保存。[重複儲存](acceptance-results/windows-move-storage.json)十二次未增加檔案內容區塊。 | [資源量測](performance.md)只涵蓋記錄服務，不代表所有工程、整體桌面或連續多日使用。 |
| 11、12　操作與敏感資料 | [實際時間線](acceptance-results/windows-move-timeline.json)、[模擬後端介面](acceptance-results/windows-move-renderer.json)及[合成敏感資料](acceptance-results/windows-move-privacy.json)分別驗證。 | 仍需一般帳戶、實際代理權限、全按鈕及無障礙檢查。記錄庫未獨立加密，分享前需自行檢查。 |
| 其他電腦與發布 | Windows x64 [兩次獨立安裝](acceptance-results/windows-move-paired.json)各 443 項零跳過。[Linux x64](acceptance-results/linux-move-guest.json)僅測離線視窗和服務。 | 私人預覽未簽章。尚無 macOS 實包，未驗其他 CPU、所有系統版本及企業管理環境。公開前須確認倉庫名稱、授權條款和範圍。 |

## Windows 0.1.3 本機預覽 · 2026-12-27

[安裝包和便攜版校驗值](acceptance-results/windows-archive-package.json) · [本次變更](release-notes-0.1.3.md) · [圖解入門](start.html)

| 目標 | 當前證據 | 仍有限制 |
| --- | --- | --- |
| 第一次保護工程 | [中文介面測試](acceptance-results/windows-archive-first-use.json)在三個主要操作後存下第一版，用時 11.374 秒。恢復菜單後保留了新營業時間，重開時可讀四版。[獨立核對](acceptance-results/windows-archive-window-review.json) | 禁網沙箱內以系統帳戶操作，兩個路徑由測試程式代選。真人五分鐘上手仍待驗證。 |
| 原始資料夾遺失 | [實際桌面操作](acceptance-results/windows-archive-moved.json)成功匯出歷史摘要、取消復原預覽、另存新副本。[升級演練](acceptance-results/windows-archive-upgrade.json)保留決策和歷史。 | 只涵蓋已收錄資料，原會話和即時佇列不會從摘要重建。 |
| 多工程、多帳號 | [兩工程測試](acceptance-results/windows-archive-multi-project.json)分別驗證暫停、封存、取消匯入和確認新增一則備註。同一目錄兩個登記的存檔調換由合成用例驗證。 | 未使用真實多帳號，也未遷移登入狀態。 |
| 中斷和備份 | [兩輪禁網安裝](acceptance-results/windows-archive-pair.json)各通過 360 項單測，沒有跳過。[強制中斷](acceptance-results/windows-archive-restart.json)後可讀歷史並存下第四版。[12 輪復原中斷](acceptance-results/windows-archive-stress.json)均讀到完整狀態。 | 沒有重啟 Windows 或切斷主機網路。 |
| 多代理協作 | [離線佇列演練](acceptance-results/windows-archive-queue.json)驗證並行工作、中斷後接續、審查及合併的控制流程。 | 本輪只使用合成工作程序。真實 Codex 和 Antigravity 的合作證據屬於 0.1.0，不能抵作本版驗收。 |
| 發布 | [本機套件](acceptance-results/windows-archive-package.json)檢查完成。 | 未簽章、未公開上架。名稱、授權與公開範圍仍待所有者決定。 |

以下各節是過往版本的測試快照。

## Windows 0.1.2 本機預覽 · 2026-12-27

**可以先用練習專案試做一次復原。** [中文免安裝版](acceptance-results/windows-consent-first-use.json)在三個主要動作後保存第一版。測試移走菜單、修改營業時間，再只選菜單復原。程式先備份，保留了新營業時間，重開後可查看四版。這次由工具操作真實桌面介面，並代選資料夾與匯出位置。[紀錄複核](acceptance-results/windows-consent-first-use-review.json)不含安裝、閱讀或真人操作時間。新手能否在五分鐘內獨立完成，仍待實測。

[圖解入門](start.html) · [練習專案](practice/README.md) · [本版說明](release-notes-0.1.2.md) · [套件核對](acceptance-results/windows-consent-package.json)

**先確認版本。** 本節只列 0.1.2。安裝程式的 SHA-256 開頭為 `8adc308d`，免安裝 ZIP 為 `f4fd7eed`。程式未簽章，尚未公開發行。下方 0.1.1 及 0.1.0 的協作、長時間測試與歷史評分只適用於各自版本。

| 原始驗收項目 | 0.1.2 的證據和限制 |
| --- | --- |
| 1、2、5、6　真實代理開發、中斷、交接及接手 | 這次實測了[匯出文字交接稿](acceptance-results/windows-consent-first-use.json)，未啟動代理。尚未以兩款真實代理在本版完成分工、中斷、接手、審查及合併。 |
| 3、4　程式異常結束及電腦重啟 | [斷網沙箱](acceptance-results/windows-consent-application-restart.json)強制結束已安裝程式的主程序一次，重開後能讀回歷史，再存第四版。未驗證 Windows 重開機、登入自啟或斷電。 |
| 7　復原與回滾 | [單檔復原](acceptance-results/windows-consent-first-use.json)保留其他修改。以測試資料庫從 [0.1.0](acceptance-results/windows-consent-upgrade-audit.json) 及 [0.1.1](acceptance-results/windows-consent-upgrade-patch.json) 分別升級，核對暫停狀態、歷史以及從復原前的備份再還原。 |
| 8　多專案與多帳號 | [兩個練習專案](acceptance-results/windows-consent-multi.json)各自保存。暫停或封存其中一個，另一個仍有新版本。匯入只新增一則備註。不同帳號的[合成測試](acceptance-results/windows-consent-boundaries.json)未使用真人帳號。 |
| 9　斷網使用 | [一次離線安裝、移除、重裝](acceptance-results/windows-consent-guest.json)通過 14 項核心檢查及 349 項單元測試。[另一次重測](acceptance-results/windows-consent-guest-repeat.json)核心檢查通過，單元測試只通過 348 項，檔案權限繼承檢查逾時，整輪失敗。使用系統帳戶與指定目錄，未驗一般使用者的互動安裝。 |
| 10　長時開銷與穩定性 | [連續改寫](acceptance-results/windows-consent-rapid.json)和[間隔改寫](acceptance-results/windows-consent-spaced.json)的短測回讀相符。未據此認定本版通過長時間資源或穩定性驗收。 |
| 11　所有功能按鈕 | [新手流程](acceptance-results/windows-consent-ui-beginner.json)以模擬回應核對重新選擇、暫停、錯誤與取消。未逐一實測所有原生對話框、權限及按鈕狀態。 |
| 12　敏感內容 | [合成標記檢查](acceptance-results/windows-consent-privacy.json)覆蓋紀錄、匯出、再匯入和資料庫。測試範例未見標記外洩。其他格式仍可能漏判，舊紀錄不會自動清除，記錄庫沒有額外加密。 |

### 怎麼看待失敗和模擬結果

- **沙箱曾有失敗。** 保留[測試前逾時](acceptance-results/windows-consent-guest-incomplete.json)、[未觀察到執行階段](acceptance-results/windows-consent-guest-timeout.json)、[多項失敗](acceptance-results/windows-consent-guest-failures.json)、[離線預檢逾時](acceptance-results/windows-consent-guest-precheck.json)及[重測失敗](acceptance-results/windows-consent-guest-repeat.json)。各輪的測試檔案有差異，不能拼成一次通過。逾時本身不能判定檔案權限有誤。
- **介面共 89 組合成檢查。** [首次使用 12](acceptance-results/windows-consent-ui-beginner.json)、[通知 7](acceptance-results/windows-consent-ui-notice.json)、[等待重查 9](acceptance-results/windows-consent-ui-pending.json)、[復原與交接 19](acceptance-results/windows-consent-ui-recovery.json)、[需求 6](acceptance-results/windows-consent-ui-requirements.json)、[選取與確認 7](acceptance-results/windows-consent-ui-selection.json)、[協作與設定 29](acceptance-results/windows-consent-ui-states.json)。這些測試使用同一份介面程式和模擬後端。組數不等於按鈕數或覆蓋率。
- **先核對再分享。** 主要保護每份不超過 4 MiB 的合適文字和原始碼。媒體、被跳過的內容及尚未存檔的變化請另行備份。授權啟動代理後，服務商可能收到檔案與摘要，也可能使用帳戶額度。

## 歷史紀錄 · 0.1.1

[0.1.1 套件](acceptance-results/windows-patch-package.json)曾在[選擇失效後直接重送](acceptance-results/windows-patch-beginner-incomplete.json)。三處涉及保護工程、關聯會話、添加獨立環境。0.1.2 的[同組介面測試](acceptance-results/windows-consent-ui-beginner.json)顯示，失敗後須重選並再次確認。[舊版交接範例](acceptance-results/windows-patch-boundaries-incomplete.json)也曾漏掉部分敏感寫法，分享舊檔前請重新檢查。0.1.1 的[系統匣試驗](acceptance-results/windows-patch-tray-interrupted.json)出現取樣間隔異常，[服務試驗](acceptance-results/windows-patch-service-interrupted.json)查詢逾時，均未完成。

## 歷史紀錄 · 0.1.0 修正版

下表中的「修正版」指 [0.1.0 修正版](acceptance-results/windows-audit-package.json)。這版完成過[真實代理合作](acceptance-results/windows-audit-mixed.json)。另一輪[中斷與接手](acceptance-results/windows-audit-mixed-interruption.json)未能核實審查結果，沒有合併，不能算作中斷後完成整個流程。

當時按 12 項強制驗收逐項統計，6 項在修正版通過，1 項僅有更早版本的實測，5 項部分驗證。修正版的兩小時托盤驗證成功，第一輪八小時服務驗證中斷，第 10 項保留為部分驗證。另有 [331 項沙箱測試](acceptance-results/windows-audit-guest.json)，單獨列計。

| 原始強制驗收 | 最近的證據 | 沒有完成的部分 |
| --- | --- | --- |
| 1 真實 AI 編程工程 | 修正版服務以[反重力與 Codex](acceptance-results/windows-audit-mixed.json)並行寫檔，獨立審查後合併 | 僅限新建練習工程，這輪未經桌面介面 |
| 2 強制結束編程代理 | 前版 [Codex 單一工作者中斷後接續](acceptance-results/windows-live-verification.json) | 混合團隊中斷、其他成員繼續、新工作者接手及合併需在同一版驗證 |
| 3 強制結束 Blackbox | 修正版 [第三版後中斷、重開讀回再存第四版](acceptance-results/windows-audit-application-restart.json) | 只在禁網沙箱結束測試程式 |
| 4 電腦重啟及異常退出 | 部分。程式異常重開已驗 | Windows 真正重啟、登入自啟及整條佇列接續未驗 |
| 5 未完成工作交接 | 修正版服務從 [Codex 交給反重力](acceptance-results/windows-audit-mixed.json)，重新開啟後沿用首個模組與決策 | 尚未覆蓋所有方向與代理 |
| 6 接收方實際接續 | 修正版服務[合併後重跑 5 項測試及 24 個獨立案例](acceptance-results/windows-audit-mixed-build.json) | 沒有遷移原生帳號或完整聊天 |
| 7 錯誤修改及回滾 | 修正版 [復原菜單、保留營業時間](acceptance-results/windows-audit-first-use.json)，也通過[跨版還原](acceptance-results/windows-audit-upgrade.json) | 同名檔案與目錄衝突時仍須用另存副本 |
| 8 多工程和多帳號 | 部分。[兩工程各自保存](acceptance-results/windows-audit-multi.json)，不同設定目錄用合成資料測試 | 真實多帳號隔離未驗，不能辨識同一設定目錄內的無提示切號 |
| 9 斷網核心功能 | 修正版 [禁網沙箱的 14 項服務檢查](acceptance-results/windows-audit-guest.json) | 系統帳戶、指定路徑，未實測新手安裝 |
| 10 長時開銷及穩定性 | 部分。修正版[托盤兩小時 240/240](acceptance-results/windows-audit-desktop-120-review.json) | [八小時服務試驗](acceptance-results/windows-audit-service-interrupted.json)在核對 474 次後查詢超時，[五組失敗紀錄](performance.md)均已保留 |
| 11 所有功能按鈕 | 部分。[62 項合成介面檢查](audit.zh-Hant.md)及部分真實桌面操作 | 未完成全部原生選檔、系統授權和異常路徑 |
| 12 敏感資料檢查 | 部分。[資料庫測試](acceptance-results/windows-audit-packed.json)及[遮蓋修正](../tests/test_privacy_assignments.py)通過 | 舊匯出仍需檢查，記錄庫沒有獨立加密，無法排除未知格式 |

### 影響正式交付的缺口

1. **協作調度。** 現有依賴是開發、測試並行，再由第三個程序審查。缺少任意大型任務的動態拆解、通用主代理和跨階段自動排程。修正版四個獨立進程已完成一輪真實交接。混合團隊中斷後的接續試驗尚未完成合併。
2. **模型與身分。** 反重力使用預設環境，無法原生續接歷史聊天。反重力獨自審查時沒有可核實的退出碼，不能批准合併。Gemini CLI 和 Claude Code 使用合成記錄測試。沒有連接或登入 Claude Code。
3. **零基礎體驗。** 已有[可複製的練習工程](practice/README.md)和圖解。需要普通帳戶的互動安裝、真人計時和完整按鈕測試。
4. **發行。** 本機已有 Windows 套件、獨立建置原始碼、測試與發行流程。公開前仍需名稱、授權、公開範圍確認與第三方分發覆核。尚未簽章或公開。

[修正版完整缺陷表](audit.zh-Hant.md) · [實測紀錄](acceptance-results.md) · [離線驗收摘要](verification.html)

---

## 歷史紀錄 · 0.1.0 初版基準 57c8240

以下保留修正前的驗收範圍。「本版」均指該次基準。

**可以在 Windows 上試用工程保護、檔案救援與受控協作。完整驗收仍有缺口。** 最有力的證據是桌面程式救回誤刪檔案、離線中斷後繼續保存，以及兩種真實編程工具分工、審查與合併。尚待證明的重點是混合團隊遇到中斷時能否接續、不同帳號的隔離，以及新手能否獨立完成安裝和首次保護。

本表以 [Windows 交付紀錄](acceptance-results.md) 的 **57c8240** 為準。[安裝器](acceptance-results/windows-delivery-package.json) SHA-256 開頭為 0907a444，程式檔案樹開頭為 8b4fe96b。後續修訂須另行驗收。本表只整理現有資料，不增加測試次數。

- **本版實測**代表有對應的本版執行紀錄。**前版實測**只支持當次版本。
- **合成**代表使用人工建立的紀錄或模擬回應。**未驗**代表現有證據不足。**未實作**代表本版沒有這項能力。
- **部分符合**代表有可用路徑，但仍有限制。下文引用的功能文件說明設計與操作，不能單憑文件判定通過。

### 普通使用者能做什麼

| 原始要求 | 目前可用範圍與限制 |
| --- | --- |
| 獨立圖形介面、雙語、簡單首頁 | [使用手冊](guide.zh-CN.md)列出工程總覽、時間線、恢復與交接、設定。首頁可查工程、代理、保護狀態和保存時間。**本版實測**中文基本流程。英文全流程及每個按鈕仍待實機驗證。 |
| 安裝後偵測代理、選工程或會話、一鍵開始 | [接入說明](agent-support.md)列出本機工具偵測與授權範圍。可先選資料夾開始保護，再選擇要關聯的紀錄。偵測到執行檔無法證明已登入。**未實作**通用桌面程式、瀏覽器和雲端對話擷取。 |
| 自動保存需求、對話、命令、測試、決策與進度 | [紀錄協議](protocol.zh-CN.md)區分使用者要求、代理陳述、工具證據及未知項目。資料取自獲授權紀錄、協作任務、備註和快照。外部終端未留下的命令、背景程序狀態及未記錄的決策無法補回。 |
| 工程時間機、目錄和 Git 變化 | [檔案歷史](vault.zh-CN.md)支援瀏覽、比較、選擇性恢復、確認及寫入前備份。原路徑失效可另存新副本。單檔上限 4 MiB，未存檔編輯、媒體及排除項需另備份。[連寫 60 次](acceptance-results/windows-delivery-rapid.json)每次都有掃描，兩次掃描之間仍可能合併多次編輯。 |
| 終端關閉、崩潰、對話遺失、上下文耗盡或換模型 | [恢復與交接](guide.zh-CN.md)可先看已保存的目標、進度及下一步。符合條件才提供原生恢復入口，缺少原會話時只能提供接續材料。**未驗**真實帳號的原生恢復和每種中斷情境。 |
| 一鍵跨模型交接、可追溯、無額外付費 API | [開放格式 1.0](protocol.zh-CN.md)保留目標、架構、變更、事件來源、測試、決策與待辦，可輸出文字或 JSON。摘要最多選取 32 條事件，標明省略。啟動代理前需授權，可能消耗既有帳號額度。匯入僅增加一條待核實紀錄。 |
| 多工程、多帳號、托盤和背景保護 | [本版雙工程](acceptance-results/windows-delivery-multi.json)驗證暫停、歸檔與匯入互不干擾。[架構](architecture.zh-CN.md)提供托盤、完整退出及安裝版選用登入啟動。帳號依獨立設定目錄分隔，無法可靠識別同目錄切換的帳號。 |

**代理接入有不同的驗證程度。** [接入對照](agent-support.md)涵蓋 Codex CLI、Claude Code、Gemini CLI 及實驗性的 Antigravity CLI。交付版實際執行了 Codex 和 Antigravity。Claude Code 與 Gemini CLI 的歷史格式只有合成驗證。Antigravity 只用預設環境，尚未實作舊對話匯入和原生恢復。Claude Code 與 Antigravity 的啟動權限預設關閉。

### 多代理協作逐項對照

| 目標 | 證據與未達範圍 |
| --- | --- |
| 自動分解、指派、依賴和驗收標準 | **部分符合。** [排程規則](scheduler.md)將需求整理為開發、測試及審查。開發與測試並行，兩者完成後才審查。可交換角色。[排程器](../blackbox/scheduler.py)採固定依賴圖，未實作任意層級的子任務規劃及動態擴充團隊。 |
| 同模型、跨模型、主代理與工作代理 | [本版觀察](acceptance-results/windows-delivery-inspection.json)記錄 Antigravity 開發、Codex 寫測試及另一個 Codex 程序審查。[前版先行代理](acceptance-results/windows-mixed-lead-verification.json)曾由 Codex 開始後交給混合團隊。常駐主代理自主調度及 Claude、Gemini 真實組隊未驗。 |
| 任務監看、重試、改派、暫停、繼續、停止與人工接管 | [協作手冊](guide.zh-CN.md)列出控制方式。中斷或異常退出最多自動重試一次，改派受授權範圍限制。交接開發方不會自動換成測試方。額度受限不會自動切換帳號。完整故障矩陣未驗。 |
| 工作隔離、所有權、衝突及受控整合 | [本版合併](acceptance-results/windows-delivery-integrated.json)核對兩份檔案、審批摘要和備份。工作副本分開，衝突或證據不足時需重新審查。沒有在這輪真實協作中製造同檔衝突。副本仍繼承本機權限，不能隔離惡意程式。 |
| 共用工程記憶、獨立品質審查 | [協作設計](scheduler.md)共用本次需求、介面約定、受保護檔案和另行核准的摘要。審查要有檔案與測試證據。部分合併改變受測組合，需再測。測試檔案與輸出的逐模組比對主要支援 Python。 |
| 極簡啟動、狀態保存與安全接續 | 輸入需求、核對成員、啟動。分享歷史與寫回原工程需另行確認。[本版紀錄](acceptance-results.md)證明重開後可核對提案再合併。**未驗**混合代理工作途中整機重啟後恢復整條佇列。 |

**獨立協作驗收仍待補一項關鍵實測。** [本版復核](acceptance-results/windows-delivery-merge.json)觀察到三個獨立程序、兩個並行作者、各自的檔案和成功整合。編譯、10 項生成測試、24 個補充輸入及命令列輸出通過。該次練習由執行驗收的 Codex 檢查後確認合併。[前版同服務商中斷](acceptance-results/windows-live-verification.json)證明另一工作者可繼續。要完整通過，需在同一候選版混合團隊中中斷一個工作者，核對其餘任務繼續、新程序接手、無覆寫，再重新編譯、測試與執行。

### 原始 12 項強制驗收

| 項次與情境 | 判定及可查紀錄 |
| --- | --- |
| 1 真實 AI 工程 | **本版實測。** [時長轉換練習](acceptance-results/windows-delivery-inspection.json)有真實 CLI、工作狀態、檔案及測試紀錄。範圍限練習工程。 |
| 2 強制結束代理 | **前版實測。** [Codex 測試工作者](acceptance-results/windows-live-verification.json)中斷後由新程序接手。本版未重做。 |
| 3 強制結束 Blackbox | **本版實測。** [離線重開摘要](acceptance-results/windows-delivery-application-restart.json)記錄兩版起始、第三版後中斷、重開再存第四版。公開摘要未附安裝包雜湊，不能單靠此檔重新綁定安裝包。 |
| 4 電腦重啟與異常退出 | **部分符合。** 已驗應用中斷。Windows 重新開機、登入自啟與突然掉電[未驗](vm-acceptance.md)。 |
| 5 將未完成工作交給另一真實代理 | **前版實測。** [先行任務](acceptance-results/windows-mixed-lead-verification.json)由 Codex 寫入模組，重開服務後 Antigravity 接手。 |
| 6 接收者能繼續 | **前版實測。** [接續過程](acceptance-results.md)核對接收程式使用原模組及新增決定。原始對話與登入狀態未遷移。 |
| 7 錯誤修改與回滾 | **本版實測。** [桌面救援](acceptance-results/windows-delivery-first-use.json)只找回被刪菜單，保留已改營業時間，備份並核對四版。 |
| 8 多工程與多帳號 | **部分符合。** [雙工程](acceptance-results/windows-delivery-multi.json)實測零代理任務。[設定目錄隔離](acceptance-results/windows-delivery-packed.json)使用合成資料，尚無兩個真實帳號的交叉驗證。 |
| 9 斷網使用核心功能 | **本版實測。** [禁網沙箱](acceptance-results/windows-delivery-guest.json)從開機即離線，14 項服務檢查和 316 項單測通過，零略過。環境為 LocalSystem、工作階段 0、自選安裝路徑。 |
| 10 長時資源和穩定性 | **本版實測。** [托盤兩小時](acceptance-results/windows-delivery-desktop-120-review.json)記錄 240 次保存，最慢 2.112 秒。Electron 平均 CPU 0.1845%，工作集峰值 403,872 KiB。數字不含代理與 Python 服務，詳見[效能範圍](performance.md)。 |
| 11 全部按鈕 | **部分符合。** [互動覆蓋表](interaction-coverage.md)列出真實桌面及模擬後端的不同範圍。原生選檔、全部錯誤與取消分支尚未逐一實測。 |
| 12 機密外洩檢查 | **合成測試。** [內置服務](acceptance-results/windows-delivery-packed.json)檢查 13 個資料庫、4,481 行及 109 個解壓資料塊。未檢出所植入的敏感標記。未證明所有紀錄或匯出均無機密，資料庫沒有另行加密。 |

### 使用門檻與下一輪驗收

[本版中文便攜介面](acceptance-results/windows-delivery-first-use.json)由自動化完成三個主要動作，歡迎頁到首次保存為 716 毫秒。測試提供選檔路徑，計時不含安裝、閱讀及真人操作。保護檔案無需命令、登入或付費 API。**真人五分鐘目標未驗。**

下一輪應依[新手試用表](first-use-trial.md)，另從安裝起算，在一般 Windows 帳號上讓首次使用者不看文件完成首次保存。記錄主要點擊數、是否需要提示、是否能辨識未保存項目、讀懂錯誤、只恢復指定檔案及分辨本地匯出與授權分享。另依[虛擬機流程](vm-acceptance.md)驗證登入啟動與重啟，不對日常工作環境注入故障。

### 開源及最終交付

| 交付項目 | 目前狀態 |
| --- | --- |
| 1 Windows 軟體、2 獨立建置原始碼 | [安裝與移除](install.zh-CN.md)涵蓋安裝及便攜版。[獨立重建](acceptance-results/windows-delivery-rebuild.json)的程式檔案樹、桌面執行檔及便攜 ZIP 一致，安裝器雜湊不同。[架構](architecture.zh-CN.md)使用 Electron、React、TypeScript、Python 與 SQLite。macOS、Linux 未驗。 |
| 3 保護恢復與交接、4 獨立驗收、5 結果限制 | [獨立驗收流程](acceptance.md)、[實測結果](acceptance-results.md)及[隱私限制](privacy.md)均有記錄。測試程式能核對現存證據，不能認證原始紀錄的來源。 |
| 6 開源倉庫 | 已有[中文](../README.md)和[英文](../README.en.md)說明、[調研](research.md)、[協議](protocol.zh-CN.md)、[安全政策](../SECURITY.md)、[變更紀錄](../CHANGELOG.md)、[貢獻指南](../CONTRIBUTING.md)、[持續整合](workflows/ci.yml.example)與[發布設定](workflows/release.yml.example)。目前以範本提供，尚未在 GitHub 啟用。 |
| 7 簡明指南 | [圖解入門](start.html)、[操作手冊](guide.zh-CN.md)及[急救卡](first-aid.md)可在本機查閱。 |

**尚未公開發行。** [本版說明](release-notes-0.1.0.md)列明安裝包未簽章。原始碼暫採 [Apache-2.0](../LICENSE)。公開前仍須檢查敏感資料與提交歷史，由擁有者確認名稱、授權及公開範圍。二進位分發另需完成[相依元件清單](dependencies.md)與[授權覆核](distribution-review.md)所列的原始碼提供方式、執行庫和安裝器元件問題。
