# LedgerGate for ERPNext

面向 AI Agent 的受控财务自动化 Gateway。它补充 Frappe 原生 MCP，不替代 ERPNext 会计引擎。

<p align="center"><a href="docs/assets/trust-boundaries.svg"><img src="docs/assets/trust-boundaries.svg" width="100%" alt="Three independent LedgerGate services for routine drafts, approved operator actions and read-only PDF export"></a></p>
<p align="center"><sub>根据源码绘制的三类独立权限边界，不包含客户、凭据或实际账务数据。</sub></p>

- 34 个类型化业务工具，客户及供应商、采购销售发票、付款草稿、报表、银行对账、PDF 与执行审计。
- 日常建档及草稿可自动执行，最终签发通过冻结申请及独立执行权限。
- Paperclip 原生审批可选接入；默认使用可信操作员 CLI。外部代理模式依赖实际审批系统与隔离凭证，并非签名的人类审批证明。
- 独立配置、SQLite 持久化、幂等键、未知结果隔离、真实 ERP 读回验证、草稿水印。
- Apache-2.0，自托管免费；基础设施及第三方服务费用另计。

当前为 Alpha：实际 ERP 只读兼容性及模拟全工具测试已经完成，生产写入、签发、银行对账、邮件和 Paperclip 端到端审批仍需在测试公司验收。不要将正式财务凭证用于 CI。

详见 [English README](README.md)、[部署](docs/deployment.md)、[Paperclip 审批](docs/paperclip.md)、[工具](docs/tools.md)、[安全模型](docs/security-model.md)、[竞品比较](docs/comparison.md)。
