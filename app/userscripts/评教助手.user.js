// ==UserScript==
// @name         评教助手
// @namespace    http://tampermonkey.net/
// @version      6.5
// @description  全部选择优秀，处理弹窗，跳过已评，开局自动修改每页显示30条
// @author       shnnovn
// @match        http://jwxt.synu.edu.cn/*
// @grant        GM_addStyle
// ==/UserScript==

(function() {
    'use strict';

    // 本地集成修改：正方评教页可能把课程列表和评价表单拆在 iframe/frame 中，
    // 统一收集同源文档，保证跨框架查找元素。
    function collectDocuments() {
        const docs = [document];
        const queue = [document];
        while (queue.length) {
            const current = queue.shift();
            let frames = [];
            try {
                frames = current.querySelectorAll('iframe, frame');
            } catch (e) {
                continue;
            }
            for (const frame of frames) {
                try {
                    const child = frame.contentDocument;
                    if (child && docs.indexOf(child) === -1) {
                        docs.push(child);
                        queue.push(child);
                    }
                } catch (e) {
                    // 跨域框架忽略
                }
            }
        }
        return docs;
    }

    function findById(id) {
        for (const doc of collectDocuments()) {
            const element = doc.getElementById(id);
            if (element) return element;
        }
        return null;
    }

    function queryAll(selector) {
        const result = [];
        for (const doc of collectDocuments()) {
            result.push(...doc.querySelectorAll(selector));
        }
        return result;
    }

    // --- 1. 防检测机制：仅用于按钮和链接的鼠标轨迹模拟 ---
    async function simulateHumanInteraction(element) {
        if (!element) return;
        
        const rect = element.getBoundingClientRect();
        if (rect.width === 0 || rect.height === 0) {
            element.click();
            return;
        }

        // 后台会话的页面处于 hidden 状态，浏览器会节流 setTimeout；
        // 鼠标轨迹只是拟人化，后台任务直接点击，避免 15 步等待被拖慢。
        if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
            element.click();
            return;
        }

        const targetX = rect.left + rect.width / 2 + (Math.random() * 4 - 2);
        const targetY = rect.top + rect.height / 2 + (Math.random() * 4 - 2);

        let currentX = Math.random() * window.innerWidth;
        let currentY = Math.random() * window.innerHeight;
        const steps = 15; 
        
        for (let i = 1; i <= steps; i++) {
            currentX += (targetX - currentX) * (i / steps);
            currentY += (targetY - currentY) * (i / steps);
            
            (element.ownerDocument || document).dispatchEvent(new MouseEvent('mousemove', {
                bubbles: true, cancelable: true,
                clientX: currentX, clientY: currentY
            }));
            
            await new Promise(r => setTimeout(r, 10 + Math.random() * 20));
        }

        const eventOpts = { bubbles: true, cancelable: true, clientX: targetX, clientY: targetY };
        
        element.dispatchEvent(new MouseEvent('mouseover', eventOpts));
        await new Promise(r => setTimeout(r, 20));
        
        element.dispatchEvent(new MouseEvent('mousedown', eventOpts));
        await new Promise(r => setTimeout(r, 30)); 
        
        element.dispatchEvent(new MouseEvent('mouseup', eventOpts));
        
        element.click(); 
    }

    async function selectEvaluationRow(target) {
        const row = target.closest ? target.closest('tr') : null;
        const clickTarget = row || target;

        if (row && row.id && typeof jQuery !== 'undefined') {
            try {
                const table = row.closest('table');
                const grid = table ? jQuery(table) : null;
                if (grid && grid.length && typeof grid.jqGrid === 'function') {
                    grid.jqGrid('setSelection', row.id);
                }
            } catch (e) {
                console.log('[评教助手] jqGrid 选中失败', e);
            }
        }

        await simulateHumanInteraction(clickTarget);

        if (typeof jQuery !== 'undefined') {
            try { jQuery(clickTarget).trigger('click'); } catch (e) {}
        }
    }

    // --- 2. UI 界面 ---
    GM_addStyle(`#eval-panel { position: fixed; bottom: 20px; right: 20px; z-index: 9999; background: #222; color: #fff; padding: 15px; border-radius: 8px; box-shadow: 0 4px 10px rgba(0,0,0,0.5); font-family: "得意黑", "Smiley Sans", "Microsoft YaHei", sans-serif; } #eval-panel button { margin: 5px; padding: 6px 12px; cursor: pointer; border: none; border-radius: 4px; font-weight: bold; } #start-btn { background: #28a745; color: white; } #stop-btn { background: #dc3545; color: white; }`);
    
    const panel = document.createElement('div');
    panel.id = 'eval-panel';
    panel.innerHTML = `
        <div style="margin-bottom:8px;">评教助手 8.1 (全部优秀)</div>
        <button id="start-btn">开始执行</button>
        <button id="stop-btn">停止</button>
        <div id="status" style="margin-top:8px; font-size:12px; color:#aaa;">准备就绪</div>
    `;
    document.body.appendChild(panel);

    // --- 3. 业务逻辑 ---
    let isRunning = false;
    const statusDiv = document.getElementById('status');
    const setStatus = (text) => { statusDiv.innerText = text; console.log("[脚本状态]", text); };

    // 新增：开局智能调整分页容量
    async function autoExpandPagination() {
        setStatus("正在检测分页设置...");
        const selects = queryAll('select');
        let targetSelect = null;
        
        // 智能寻找包含 '15' 和 '30' 选项的下拉菜单
        for (let select of selects) {
            const optionsText = Array.from(select.options).map(o => o.text.trim());
            if (optionsText.includes('15') && optionsText.includes('30')) {
                targetSelect = select;
                break;
            }
        }

        if (targetSelect) {
            const currentValue = targetSelect.options[targetSelect.selectedIndex].text.trim();
            // 如果当前不是 30（或更大），则切换到 30
            if (currentValue === '15' || parseInt(currentValue) < 30) {
                setStatus("正在将每页显示数量调整为 30...");
                
                // 选中 30 对应的 option
                for (let opt of targetSelect.options) {
                    if (opt.text.trim() === '30' || opt.value === '30') {
                        opt.selected = true;
                        targetSelect.value = opt.value;
                        break;
                    }
                }
                
                // 触发网页框架的变更事件，让它去后台拉取 30 条数据
                targetSelect.dispatchEvent(new Event('change', { bubbles: true }));
                
                // 等待 3 秒钟，确保表格数据 Ajax 加载完成
                await new Promise(r => setTimeout(r, 3000));
                setStatus("分页调整完毕！");
            } else {
                console.log("分页无需调整，当前容量：" + currentValue);
            }
        } else {
            console.log("未找到底部分页菜单，直接继续执行。");
        }
    }

    // 寻找并跳转到下一个未评教师
    async function jumpToNextUnrated() {
        setStatus("寻找下一个未评对象...");
        const allElements = queryAll('tr, td, a, span');
        let nextTarget = null;
        for (let el of allElements) {
            if (el.innerText && el.innerText.trim() === '未评' && el.offsetWidth > 0) {
                nextTarget = el;
                break;
            }
        }

        if (nextTarget) {
            setStatus("正在跳转到未评教师...");
            await selectEvaluationRow(nextTarget);
            await new Promise(r => setTimeout(r, 2500));
            runTask(); 
        } else {
            setStatus("未找到未评对象，评教已全部完成！");
            isRunning = false;
        }
    }

    async function runTask() {
        if (!isRunning) return;

        // 检查是否有提交按钮（跳过已评过的教师）
        const submitBtn = findById('btn_xspj_tj');
        if (!submitBtn || submitBtn.offsetWidth === 0 || submitBtn.disabled) {
            const denied = collectDocuments().some(function (doc) {
                try {
                    return doc.body && doc.body.innerText.indexOf('没有访问权限') !== -1;
                } catch (e) {
                    return false;
                }
            });
            if (denied) {
                setStatus("评教内容没有访问权限，已停止");
                isRunning = false;
                return;
            }
            setStatus("当前教师已评价，准备跳过...");
            await new Promise(r => setTimeout(r, 500));
            await jumpToNextUnrated();
            return; 
        }

        // 全部选择“优秀”，不再随机优/良
        setStatus("全部选择评价指标（优秀）...");
        const radios = queryAll('input.radio-pjf[type="radio"]');
        const groups = {};
        radios.forEach(r => {
            if (!groups[r.name]) groups[r.name] = [];
            groups[r.name].push(r);
        });

        const radioText = (radio) => {
            const label = radio.closest ? radio.closest('label') : null;
            if (label) return (label.innerText || '').trim();
            const parent = radio.parentElement;
            return parent ? (parent.innerText || '').trim() : '';
        };

        for (let name in groups) {
            if (!isRunning) return;
            const options = groups[name];
            // 优先 value=0（正方“优秀”），其次按选项文字兜底
            const targetRadio = options.find(r => r.value === '0')
                || options.find(r => /优秀|^优$/.test(radioText(r)))
                || options[0];

            if (targetRadio) {
                targetRadio.checked = true;
                targetRadio.dispatchEvent(new Event('change', { bubbles: true }));
                targetRadio.dispatchEvent(new Event('click', { bubbles: true }));
            }
        }

        setStatus("准备点击提交...");
        await new Promise(r => setTimeout(r, 1000)); 
        if (!isRunning) return;

        if (submitBtn) {
            await simulateHumanInteraction(submitBtn);
            
            // 捕捉成功弹窗
            setStatus("等待成功弹窗...");
            let confirmBtn = null;
            for (let i = 0; i < 10; i++) {
                await new Promise(r => setTimeout(r, 500));
                if (!isRunning) return;
                
                const btnOk = findById('btn_ok');
                if (btnOk && (btnOk.offsetWidth > 0 || document.visibilityState === 'hidden')) {
                    confirmBtn = btnOk;
                    break;
                }
            }

            if (confirmBtn) {
                setStatus("点击弹窗 [确定] 按钮...");
                await simulateHumanInteraction(confirmBtn);
                await new Promise(r => setTimeout(r, 2000));
            } else {
                console.warn("未检测到 ID 为 btn_ok 的按钮");
            }

            if (!isRunning) return;

            // 评完当前这个后，寻找下一个
            await jumpToNextUnrated();
        }
    }

    // 修改启动按钮的逻辑，加入 autoExpandPagination
    document.getElementById('start-btn').onclick = async () => { 
        if(!isRunning) { 
            isRunning = true; 
            setStatus("初始化中...");
            await autoExpandPagination(); // 启动时强制检测并修改分页
            runTask(); 
        } 
    };
    
    document.getElementById('stop-btn').onclick = () => { isRunning = false; setStatus("已停止"); };
})();