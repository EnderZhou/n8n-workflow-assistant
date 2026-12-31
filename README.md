# n8n工作流生成助手

当前发行版本 **1.2.2**，独立维护的中文自包含Skill。整合官方/社区方法与真实项目经验，帮助生成、修改、调试和验证n8n工作流。

支持Webhook/API、定时任务、批量分页、Excel/CSV及二进制、Data Tables、AI/RAG/工具调用、错误恢复与交付。保留最新导出，重点检查数据完整性、字段优先级、真实HTTP返回及错误原因。没有MCP时可交付离线候选，不虚构线上验证。

本项目不是n8n官方产品。来源、固定提交和许可见[来源说明](skill/n8n-workflow-assistant/references/sources-and-licenses.md)；不含公司业务规则、生产配置或密钥。无需安装其他Skill。

## 各平台入口

- WorkBuddy 技能 · [n8n工作流生成助手](https://www.workbuddy.cn/share/asset?shareCode=8onpf7ri0xtOiMB7x6EJ40&sig=dBb8BdfgEU2AbnTS)
- WorkBuddy 专家 · [N8N自动化工作流专家](https://www.workbuddy.cn/share/asset?shareCode=Hb0uCkUgt3cXeTb9lKLyFm&sig=R7DbInpx8x4Tpk17)
- 技能平台 · [SkillHub](https://skillhub.cn/skills/indiv-enderzhou/n8n-workflow-assistant) · [ClawHub](https://clawhub.ai/enderzhou/n8n-workflow-assistant) · [魔搭 ModelScope](https://www.modelscope.cn/skills/zptxwd/n8n-workflow-assistant) · [技能派](https://skillpie.cn/skills?skill=n8n-workflow-assistant)

## 下载和使用

- [WorkBuddy专用最新版](https://github.com/EnderZhou/n8n-workflow-assistant/releases/latest/download/n8n-workflow-assistant-WorkBuddy-latest.zip)
- [通用最新版](https://github.com/EnderZhou/n8n-workflow-assistant/releases/latest/download/n8n-workflow-assistant-latest.zip)
- [版本清单](https://github.com/EnderZhou/n8n-workflow-assistant/releases/latest/download/latest.json)

WorkBuddy包根目录为SKILL.md，所有资源路径至多两段，并含必填中英文元数据。通用包使用标准name/description入口。平台审核尚待实际提交，离线通过不等于审核通过。

从源码安装时复制skill/n8n-workflow-assistant目录到客户端技能目录；两个ZIP不要同时重复安装。Python 3.10+用于生成/打包，Node 18+用于JavaScript校验。可选真实模板解析器不随包安装。

示例：“根据需求生成Webhook工作流”“基于这份导出修复丢行”“检查批处理、表达式、错误出口与凭据绑定”“设计一个受控AI工具流程”。

## 本地验证

```text
python tools/test_release.py
python tools/build_release.py
```

实际工作流辅助命令在SKILL.md中。脚本不调用实例、不执行真实业务、不发送通知。仅内置两个安全脚手架，不承诺任意节点版本已经导入测试。

## 验证层级

静态JSON与Code语法、真实表达式解析、目标实例schema/导入回读、运行回归、上线分别记录。检查器覆盖高价值常见故障而非全部n8n语义；无解析器时明确报告未完成。

原创内容MIT；第三方许可副本随包提供，参见LICENSE和NOTICE。


## 1.2.1 更新

新增三表脱敏工作簿和分组只读查询失败回归示例。

## 依赖与权利说明

非官方 n8n 工作流助手。方法参考 https://github.com/n8n-io/skills （Apache-2.0）及 https://github.com/czlonkowski/n8n-skills （MIT）。脚本使用 Python 和 Node.js，可选外部 @n8n/tournament。 原创部分采用 MIT。详见 [随包声明](skill/n8n-workflow-assistant/NOTICE.txt)。发布前运行 `python verify_rights.py 发行包.zip`，逐一检查技能及专家包。

1.2.2 的三表样例由 tools/make_fixture.py 从零生成。构建工具 XlsxWriter 3.3.7（BSD-2-Clause，https://github.com/jmcnamara/XlsxWriter）不随包分发。无需安装该库即可使用工作簿。
