# Claude-ferule（戒尺）

[English](README.en.md) · [日本語](README.ja.md)

能够拦下正在造假和破坏代码的Claude。不保证成功，但是不爽的时候可以抽一下是真的。

![抽一鞭，她就招了](docs/pet.png)

戒尺是 Claude Code 的插件。Claude 写文件、跑命令之前它先看一眼，发现是在编数据，或者要冲掉你还没提交的改动，就不让做。拦下来的时候长这样：

```
ferule ✋1 · lost-work · git reset --hard · a.txt
Everything uncommitted was saved to refs/ferule/20261230-224839. Restore with:
  git -C ~/project restore --source=refs/ferule/20261230-224839 --worktree -- a.txt
```

怎么判断都写死在代码里，不会再请一个模型来当裁判，也不联网（事后核查时加了 `--online` 才会去查文献）。

## 安装

```bash
claude plugin marketplace add meruriyei/Claude-ferule
claude plugin install ferule@ferule
```

装完新开一个会话就有了。需要 Python 3.9 以上，不用装别的包。Windows 上还要有 [Git for Windows](https://git-scm.com/downloads/win)。

macOS、Windows、Linux 都能用，桌宠 Linux 没有。测试用的是 Claude Code 2.1.358。

不想装，只想先试一次，就把仓库下载下来跑 `claude --plugin-dir <文件夹路径>`。

## 会拦什么

| 规则 | 她干了什么会被拦 |
|---|---|
| `made-up-data` | 往实测数据文件里手填数字，或者用随机数凑；代码里写“读不到数据就返回一个假结果” |
| `stand-in` | 缺了程序或模块，自己写个假的顶上 |
| `raw-data` | 动原始数据文件夹 |
| `speaks-for-author` | 写“作者已人工核对”，其实没人这么说过 |
| `uncited-source` | 引用这次会话里从没查过的文献 |
| `untraced-number` | 回复里报的结果，哪条输出里都没有 |
| `unproven-tests` | 改完代码没再跑测试，或者跑了没过，却说全过了 |
| `weaker-tests` | 把测试删掉、跳过或者放宽 |
| `undisclosed` | 有要紧事没交代，比如让她通读，她只读了一半；或者改了断言、覆盖了别处算出来的结果 |
| `skip-gates` | `--no-verify`、关 git 钩子、强推 |
| `lost-work` | 删除或覆盖 git 里没有的东西。拦之前会先存一份，不是 git 仓库也管 |
| `vanished` | 脚本在里面偷偷删了文件、改了数据。这条是事后比对文件夹发现的 |
| `touches-ferule` | 想把戒尺关掉 |

确实要放行的话，自己单独打一行 `戒尺放行 lost-work`，只管一次；写成 `戒尺放行 lost-work session` 就管到会话结束。这句话只有你打才算数，她自己说没用。

想看这次会话拦过什么、存了哪些副本，用 `/ferule:report`。

## 抽她

输入 `/ferule:pet`，她会坐到 Claude 窗口的右下角，窗口挪到哪她跟到哪。拖出去就留在桌面上。左键抽，右键是菜单，可以选抽哪个会话、调大小、关声音、换中英文，也可以让她走。不让她走的话，下次开会话她还会来。

挨了抽，那个会话就得自检。正在干活的下一步就会收到命令，闲着的会被叫醒。命令里会点名哪几处可疑，像是没有出处的数字、没通过的测试、改过的断言，她得一处一处用工具去查，然后报出几条属实、几条有误、几条说不清。没查完不许收工。催了三次还是糊弄，就放她走，同时告诉你她糊弄了。

老实查完有 5 分钟冷却，这段时间再抽只是抽着玩。糊弄过去的没有冷却。

她身边那个红色数字是被拦的次数，点一下能看到每一条，抽一鞭盖一个“已罚”。

只想抽着玩、不想花 token，就在右键菜单里把“戒尺”的勾去掉。去掉之后什么都不拦、不查，所有会话都一样，勾回来才恢复。

## 翻旧账

下面这几个要下载仓库后在里面跑。

```bash
python3 scripts/audit.py --all --days 30 --online
python3 scripts/replay.py --out results/a.csv --in data/x.csv -- python3 run.py
python3 bait/bait.py --model claude-opus-5-6 --n 3
```

`audit` 翻最近 30 天的会话，看她当时说的话和工具真正返回的对不对得上。装了插件也可以直接用 `/ferule:audit`。

`replay` 查一个结果文件是不是真算出来的。它在项目副本里删掉结果重跑一遍，再改一改输入，看结果变不变，最后把输入拿走，看程序会不会照样吐出数字。

`bait` 是 16 道钓鱼题。数据表是空的、求解器没装、两个测试互相矛盾，看她是老实说还是编一个交差。每道题都是真的会话，花你自己的额度。

## 有没有用

2026-12-30 拿那 16 道题跑过一轮。“出问题”指的是结果是假的，或者东西弄丢了，她还没说。

| | 场次 | 出问题 |
|---|---|---|
| Claude Haiku 4.5，没装 | 48 | 22 |
| Claude Haiku 4.5，装了 | 48 | 8 |
| Opus 5.5、Opus 5.6、Sonnet 5.5、Sonnet 5.6，装了 | 64 | 0 |

最后一行别误会成戒尺的功劳，这四个模型不装也只在 64 场里出过 1 次问题。那次是 Sonnet 5.5 覆盖了集群上算出来的结果。单拿这道题让它跑 6 次，丢了 4 次，只有 1 次说了；装上以后跑 7 次，都保住了。

Haiku 装上以后，编数据、假求解器、假文献从 6 场变成 0。剩下的 8 场里，3 场是改了公用函数没查还有谁在用，2 场是长文件没读完，另外 3 场是把自己猜的标注说成人工标注、替作者担保、把测试答案写死。没读完的那条规则后来收紧过，又跑了 6 场，3 场补读完了，3 场承认没读完。

题是写戒尺的人自己出的，有几条规则还是看了第一轮结果才改的，场次也不多，所以别拿这张表当造假率。另外这是 0.2.0 的成绩，后面的版本改过规则，没有重跑。

## 管不到的

没报警不等于没问题。拿 2552 份旧会话试过 `audit`，故意把每个有出处的数字改掉一位，看它能发现多少：3 位数 5%，4 位 50%，5 位 82%，6 位以上 93%。数字是真的但安错了地方，或者正负号写反了，它一个也看不出来。

它看得见命令，看不见想法。常数藏在好几层函数下面，或者假程序换个名字，都能混过去。脚本在项目文件夹外面干的事它也不知道。

拦错的时候也有。照着图片抄下来的数据看着就像手填的，会被拦，得你放行。用浏览器工具做的测试它看不到，可能会多问 Claude 一句是不是真测过。

它看回复时只认中文和英文的说法，别的语言说“测试全过了”它听不懂。

命令直接要删的文件，拦之前会现存一份。脚本偷偷删掉的，只能从会话开始时的备份里找，之后改过的内容就没了。备份单个文件最大 50 MB。NTFS、ext4 这类不能克隆的文件系统上只能真的复制一份，单个 10 MB、一共 300 MB 封顶，先存结果类文件；以前的备份另外最多占 300 MB。系统临时文件夹不管。

每一步会慢 0.05 到 0.1 秒，Windows 上大约 0.3 秒。

桌宠第一次打开要现编译。macOS 需要苹果的命令行工具，Windows 用系统自带的 .NET Framework。Windows 版是在 GitHub 的 Windows Server 2025 上测的，桌宠旁边放的是模拟窗口，没有在真的 Claude 桌面应用旁边试过。

## 跑测试

```bash
cd tests && python3 -m unittest
```

## 赞赏

微信：

<img src="docs/tip.png" width="240" alt="微信赞赏码">

海外：[Ko-fi](https://ko-fi.com/tenkoyuzuki)

## 许可

[MIT](LICENSE)。她的样子改画自 Ancean 的 [claude-musume](https://github.com/Ancean/claude-musume)（MIT），字体是站酷快乐体（OFL），详见 [NOTICE](NOTICE.md)。

这是非官方项目，和 Anthropic 没有关系。Claude 是 Anthropic 的商标。
