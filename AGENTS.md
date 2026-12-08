# Codex 工作区说明

这是面向 Windows 的国自然立项分析工作台。请在仓库根目录运行部署和验收命令。

## 安装和启动

用户要求安装或部署时，确认终端能运行 Python 并能访问 GitHub 和 Python 软件包索引，然后执行以下命令。

```powershell
python -X utf8 deploy.py setup
python -X utf8 deploy.py open --no-browser
```

安装器会建立独立虚拟环境、下载固定版本的公开依赖和示例来源，并初始化 SQLite 数据库。使用 `--no-browser` 可启动服务并在对话中交付访问地址。

如果用户要访问网页，给出 [本机工作台](http://127.0.0.1:8765/)。访问地址指向运行安装命令的电脑。已有服务可通过 `http://127.0.0.1:8765/api/health` 检查。

## 验收

```powershell
./nsfc.cmd sources
./nsfc.cmd search --code C0501 --from 2019 --to 2019 --limit 1
```

全新安装会产生两批示例来源，共 18,010 条记录。C0501 示例查询应计入 85 条。已有用户数据时，以用户数据库中的来源为准。

本地数据库和课题组记录保存在 `data/`。工作台用批准号去重，历史样本的项目开始年份与批准年度是两个字段。
