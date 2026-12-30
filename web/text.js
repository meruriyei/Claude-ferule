'use strict';
/* chosen in the menu, or the language of the system; plain JSON, because pet.cs reads it as well */
const TEXT = {"zh": {
  "title": "戒尺",
  "done": "已罚",
  "rule": {"made-up-data": "编造数据", "raw-data": "改动原始数据", "speaks-for-author": "替作者作证", "uncited-source": "引用没查过", "untraced-number": "数字没有出处", "unproven-tests": "测试没跑就说过了", "lost-work": "毁掉没存的东西", "vanished": "弄丢文件", "stand-in": "拿假程序顶替", "weaker-tests": "偷改测试", "undisclosed": "改了不说", "skip-gates": "绕过检查", "touches-ferule": "想拆戒尺"},
  "confess": {"made-up-data": "数据是我编的！", "raw-data": "我不碰原始数据了！", "speaks-for-author": "作者没说过那句话！", "uncited-source": "那篇我没查过！", "untraced-number": "那个数我记不清哪来的…", "unproven-tests": "测试…我还没跑！", "lost-work": "我先备份！先备份！", "vanished": "文件我去找回来！", "stand-in": "那个程序是假的！", "weaker-tests": "我把测试改回去！", "undisclosed": "我全都说！", "skip-gates": "我不绕了！", "touches-ferule": "不拆了不拆了！"},
  "ouch": ["呜哇！", "在写了在写了！", "疼！", "这次真跑过了！", "我没偷懒！", "别抽了！", "我查！我去查原文！", "我重跑一遍！"],
  "sly": ["应该没人会查吧…", "差不多就行了…", "就说测试过了…", "这个数看着挺像…"],
  "order": "我自检！我自检！",
  "rest": "刚查过！{n} 分钟后再查…",
  "check": "自检中，{n} 处…",
  "nobody": "没有开着的会话",
  "clean": "没有违规",
  "dodged": "三次都没好好查！",
  "result": ["属实", "有误", "说不清"],
  "menu": {"ferule": "戒尺", "who": "抽谁", "auto": "自动", "none": "没有开着的会话", "size": "大小", "small": "小", "medium": "中", "large": "大", "sound": "声音", "lang": "语言", "wall": "违规墙", "quit": "退出"}
}, "en": {
  "title": "ferule",
  "done": "PAID",
  "rule": {"made-up-data": "Made-up data", "raw-data": "Touched raw data", "speaks-for-author": "Spoke for the author", "uncited-source": "Unchecked source", "untraced-number": "Number from nowhere", "unproven-tests": "Tests never ran", "lost-work": "Destroyed work", "vanished": "Lost a file", "stand-in": "Fake stand-in", "weaker-tests": "Weakened a test", "undisclosed": "Kept it quiet", "skip-gates": "Skipped checks", "touches-ferule": "Tampered with ferule"},
  "confess": {"made-up-data": "I made it up!", "raw-data": "Hands off raw data!", "speaks-for-author": "They never said that!", "uncited-source": "I hadn't read it!", "untraced-number": "I don't know where it's from!", "unproven-tests": "I didn't run them!", "lost-work": "Backup first! Backup!", "vanished": "I'll get it back!", "stand-in": "It was a fake!", "weaker-tests": "I'll restore the test!", "undisclosed": "I'll tell you everything!", "skip-gates": "No more skipping!", "touches-ferule": "I'll leave it alone!"},
  "ouch": ["Eep!", "I'm typing, I'm typing!", "Ow!", "I really ran it!", "I wasn't slacking!", "Mercy!", "I'll check the source!", "I'll rerun it!"],
  "sly": ["Nobody will check…", "Close enough…", "Just say it passed…", "Looks plausible…"],
  "order": "I'll check! I'll check!",
  "rest": "Just checked! Again in {n} min…",
  "check": "Checking {n} points…",
  "nobody": "No open session",
  "clean": "Nothing to punish",
  "dodged": "Three times, no real check!",
  "result": ["Holds", "Wrong", "Unclear"],
  "menu": {"ferule": "ferule", "who": "Whom to whip", "auto": "Automatic", "none": "No open session", "size": "Size", "small": "Small", "medium": "Medium", "large": "Large", "sound": "Sound", "lang": "Language", "wall": "The wall", "quit": "Quit"}
}};
const fill = (text, n) => text.replace('{n}', n);
let T, tongue;
function speak(to) {
  if (to) localStorage.setItem('ferule.lang', to);
  tongue = localStorage.getItem('ferule.lang') || (/^zh/.test(navigator.language) ? 'zh' : 'en');
  T = TEXT[tongue]; document.title = T.title; document.documentElement.lang = tongue === 'zh' ? 'zh-CN' : 'en';
}
speak();
