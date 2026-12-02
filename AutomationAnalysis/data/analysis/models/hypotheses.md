# Гіпотези, критерії та протокол

Дата: 2026-10-22.

- **H1.** `Combined` кращий за КОЖЕН із шести окремих рівнів.
- **H2.** `Combined` кращий за `Combined_minus_CrossLayer` (додаткова цінність cross-layer ознак).
- **H3.** `Combined` кращий за `Combined_noDirect` (внесок прямих індикаторів WebDriverDetected, JsExecuted, UaHeadless).

Критерій контрасту (a vs b): Delta = ROC-AUC(a) - ROC-AUC(b) на pooled OOF scores з 95% percentile-bootstrap-ДІ.
Ресемплінг: human-групи (user_id) і automation families; однакові ресемпли для a і b.
Вердикт моделі: `a>b`, якщо ДІ > 0; `a<b`, якщо ДІ < 0; інакше `inconclusive`.
Вердикт гіпотези - за обома моделями; розбіжність моделей описується як залежність від моделі.
Основний зріз для H2/H3 - human_vs_browser; обидва зрізи (all, human_vs_browser) звітуються.

PR-AUC, test recall/FPR звітуються описово і у вердикт не входять.
Test recall/FPR - при порозі, обраному без test fold; вони НЕ називаються "recall при FPR<=5%".
