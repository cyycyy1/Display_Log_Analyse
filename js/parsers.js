// ============================================================
// 主机日志解析器模块 — 新增主机只需 registerHostParser() 一行
// 每个解析器接收原始日志文本，返回 [{timestamp, timestampStr, fingerId, eventType, x, y, rawTimestamp}]
// ============================================================
;(function() {
window.HOST_PARSERS = {};

window._parserWarnings = [];

// 注册主机解析器
window.registerHostParser = function(id, name, description, parseFn) {
    HOST_PARSERS[id] = { name: name, description: description, parse: parseFn };
};

// 共享常量
const STATUS = { 0xC0: 'press', 0xA0: 'release', 0x90: 'move' };

// ----- 德赛8155 (ads_ivi display_process_tp_point) -----
// 日志行（slog2 前缀带时间戳，一行一个报告，多指同行多组）：
// 示例日志 2026-05-15 13:31:05.155 ... ads_ivi[INFO]: [display_process_tp_point,420] [1:{781,835,0xc0} 2:{123,341,0x20}]
// 状态码为 8155 应用层值，需映射到标准帧 status（0xc0=按下 / 0x90=移动 / 0xa0=抬起）：
// 应用层按下、移动、抬起依次映射为标准状态码 0xc0、0x90、0xa0。
// 0xa0 及任何未收录状态码（疑似扩展帧形态，还没见过样本）→ 不猜语义：跳过该点并提醒补样本。
registerHostParser('desay8155', 'Chery 8155', 'ads_ivi display_process_tp_point 报点', function(text) {
    const events = [];
    window._parserWarnings = [];
    const RAW2STD = { 0xc0: 0xc0, 0x94: 0x90, 0x20: 0xa0 };
    const warnMap = new Map(); // 按警告内容汇总次数并保留样例
    const addWarn = (msg, sample) => {
        const w = warnMap.get(msg) || { count: 0, sample: '' };
        w.count++;
        if (!w.sample && sample) w.sample = sample.trim();
        warnMap.set(msg, w);
    };
    let fallbackMs = 0;
    // 记录上一行的真实或推算时间，供缺少时间的后续行顺延。
    let lastMs = null;
    // 只在尚未出现真实时间时从零递增，避免中间缺失时间导致回放跳回起点。
    let sawRealTimestamp = false;
    for (const line of text.split('\n')) {
        if (!line.includes('ads_ivi[INFO]') || !line.includes('display_process_tp_point')) continue;
        // 时间戳取 slog 前缀第一个；缺失时（如只贴了片段）按行序递推 16ms，保证也能画出来
        const tm = line.match(/(\d{4}[-/]\d{2}[-/]\d{2}\s+\d{2}:\d{2}:\d{2}\.\d{1,3})/);
        let tsStr, tsMs;
        if (tm) {
            tsStr = tm[1].replace(/\//g, '-').substring(0, 23);
            tsMs = window.parseLogTimestamp ? window.parseLogTimestamp(tsStr) : new Date(tsStr).getTime();
            if (isNaN(tsMs)) continue;
            sawRealTimestamp = true;
        } else {
            if (sawRealTimestamp) {
                tsMs = lastMs + 16;
                addWarn('display_process_tp_point 行缺失可识别时间戳，已按上一有效时间戳顺延生成，可能与真实时间存在偏差', line);
            } else {
                tsMs = fallbackMs;
            }
            tsStr = new Date(tsMs).toISOString().replace('T', ' ').substring(0, 23);
            fallbackMs = tsMs + 16;
        }
        lastMs = tsMs;
        // 逐点解析 [id:{x,y,0xNN} ...]
        const ptRe = /(\d+):\{(\d+),(\d+),0x([0-9a-fA-F]+)\}/g;
        let m, matched = false;
        while ((m = ptRe.exec(line)) !== null) {
            matched = true;
            const id = parseInt(m[1]), x = parseInt(m[2]), y = parseInt(m[3]);
            const rawSt = parseInt(m[4], 16);
            const stdSt = RAW2STD[rawSt];
            const eventType = STATUS[stdSt];
            if (!eventType) {
                addWarn(`状态码 0x${m[4].toUpperCase()} 不在已知表（0xc0=press / 0x94=move / 0x20=release），疑似扩展帧或新事件类型，该点已跳过`, line);
                continue;
            }
            events.push({ timestamp: tsMs, timestampStr: tsStr, fingerId: 'ID' + id, eventType, x, y, rawTimestamp: tsMs });
        }
        if (!matched) {
            addWarn('display_process_tp_point 行无法识别出任何点，可能出现了没见过的新格式/扩展帧形态，该行已跳过', line);
        }
    }
    for (const [msg, w] of warnMap) {
        let out = `${msg}（共 ${w.count} 行）`;
        if (w.sample) out += `\n    示例: ${w.sample.length > 180 ? w.sample.substring(0, 180) + '…' : w.sample}`;
        window._parserWarnings.push(out);
    }
    return events;
});

})();
