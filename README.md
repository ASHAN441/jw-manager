# 教务系统管理器

一个面向 Windows 的本地桌面工具，用于统一管理同一套教务系统的多个账号，支持快速切换，并可一键打开教务系统自动登录。当前为 MVP 版本，账号管理、切换与自动登录已经可用。

## 功能

- 新增、编辑、删除账号（昵称、用户名、密码、备注）
- 列表搜索过滤
- 将某个账号“设为当前”，并持久化保存；双击或回车也可快速切换
- 当前账号在列表中用绿色高亮和 ★ 标记
- 复制用户名 / 复制密码（密码复制后 30 秒自动清空剪贴板）
- 批量导入 CSV、导出 CSV（导出不包含密码）
- 一键打开教务系统并自动登录（使用 Edge 浏览器），登录后窗口保留给用户继续操作
- 系统地址可选外网 / 内网，也支持手动输入其他地址

## 运行

需要 Windows 自带的 Edge 浏览器，以及一个安装了 Playwright 的 Python 环境。项目已提供 `run.bat`，双击即可启动：

```powershell
run.bat
```

也可以手动运行：

```powershell
python run.py
```

> 注意：本机存在多个 Python，`run.bat` 会优先使用已装好依赖的标准 Python 3.13。如果手动运行，请使用带有 Playwright 的那个 Python。

依赖安装（若环境里还没有 Playwright）：

```powershell
python -m pip install playwright
```

本项目使用 `channel="msedge"` 驱动系统自带的 Edge，无需额外下载浏览器。

## CSV 格式

导入的 CSV 需要包含表头，至少包含以下三列：

```csv
nickname,username,password,notes
张三,zhangsan,123456,一班
李四,lisi,abcdef,
```

其中 `notes` 为可选列。文件编码支持 UTF-8 或带 BOM 的 UTF-8（可直接导入 Excel 另存的 CSV）。

## 数据与安全

- 账号数据保存在项目下的 `data/accounts.db`（SQLite），该目录已被 `.gitignore` 排除，不会提交到版本库。
- 密码使用 Windows DPAPI 以当前 Windows 用户为作用域加密，只有登录到同一个 Windows 账户时才能解密。
- 出于安全考虑，导出 CSV 不会包含密码。
- 自动登录通过驱动真实浏览器完成，密码由教务系统页面自身的脚本处理，不会明文落地。

## 测试

```powershell
python -m unittest discover -s tests -t . -v
```

## 后续规划

- 抓取成绩、课表、考试安排等数据
- 新成绩 / 新通知提醒
- 打包为独立的 Windows `.exe`
