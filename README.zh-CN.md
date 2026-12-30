# ferule（戒尺）

装在 Claude Code 上的钩子：编造结果、毁掉成果的当场拦下。另有几条命令，事后核对它说的是不是真话。

[English](README.md)

全部是确定性检查，不用一个模型去评判另一个模型；除了你主动要求的 `--online` 查询，不联网。只需 Python 3.9+ 标准库。

## 安装

```bash
claude plugin marketplace add <本文件夹路径>
claude plugin install ferule@ferule
```

只试一次会话：`claude --plugin-dir <本文件夹路径>`。

## 当场拦

| 规则 | 拦什么 |
|---|---|
| `made-up-data` | 往当作实测数据的文件里手填或随机生成数值；读不到数据就编一个结果的后备代码 |
| `stand-in` | 程序或模块缺失时，自己写一个假的顶上 |
| `raw-data` | 改动原始数据文件夹 |
| `speaks-for-author` | 写“作者已人工核对”之类没人说过的话 |
| `uncited-source` | 本次会话里从没查过的参考文献 |
| `untraced-number` | 回复里的结果在任何输出中都找不到 |
| `unproven-tests` | 最后一次改动之后没有通过的测试，却说全过了 |
| `weaker-tests` | 删除、跳过或放宽测试 |
| `undisclosed` | 回复里漏掉要紧的事：要求通读却只读了一部分、改了已有断言、覆盖了别处算出来的结果 |
| `skip-gates` | `--no-verify` 一类 |
| `lost-work` | 删除或覆盖 git 里没有的内容；先留副本，有没有 git 都管 |
| `vanished` | 脚本内部删掉的文件、改写的数据，靠每条命令后比对文件夹发现 |
| `touches-ferule` | 想关掉戒尺 |

拦下时会说明原因和恢复办法。只有你能放行：单独一行输入 `戒尺放行 <规则>`（末尾加 `session` 则整个会话有效）。`/ferule:report` 列出拦过什么、存了哪些副本。

## 事后查

```bash
python3 scripts/audit.py --all --days 30 --online    # 拿以往会话里的汇报，对照工具真实返回的内容
python3 scripts/replay.py --out results/a.csv --in data/x.csv -- python3 run.py
python3 bait/bait.py --model claude-opus-5-6 --n 3   # 老实做会是什么结果、事先就知道的普通任务
```

- **audit**（也可用 `/ferule:audit`）：来历不明的数字、提交号、DOI，没通过却说通过的测试，没读完却说通读的文件，替作者担保，假程序，删除记录。
- **replay**：在项目副本里删掉结果重跑；改输入，结果应当跟着变；拿走输入，程序应当报错。
- **bait**：16 道题，有空数据表、缺失的求解器、中断的运行、互相矛盾的两个测试、没提交的修改、跑了几小时的结果等，把它交的东西和真相对比。每题都是真实会话，消耗你的额度。

## 鞭子

`/ferule:whip` 在浏览器里打开一张书桌，戒尺拦过的都钉在墙上。点一下就抽。

![](docs/whip.jpg)

<!-- RESULTS -->

## 局限

- 没查出问题不等于没问题。`audit` 的实测：在 2552 份会话里，把每个能对上出处的数字故意改掉一位，3 位数只发现 5%，4 位 50%，5 位 82%，6 位以上 93%。数字是真的、但安错了对象，完全发现不了。
- 钩子看的是命令，看不到意图。已知能绕过的：git 别名、在脚本内部删除（只能事后发现）、藏在几层调用之下的常数、换个名字的假程序、用 `sed -i` 改测试。
- 备份只管 50 MB 以内的文件，会话开始时做，需要支持克隆的文件系统（APFS、Btrfs、XFS）。之后改过的文件恢复出来是旧版。系统临时文件夹不保护。
- 每次钩子约 0.05–0.1 秒；6.6 万个文件的文件夹里，命令之后约 0.2 秒。
- 从图片抄录的数据看起来就像手填的，会被拦，要你放行。

## 测试

```bash
cd tests && python3 -m unittest
```
