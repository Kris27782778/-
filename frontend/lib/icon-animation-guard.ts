// pulsoicon-react 的圖示在滑鼠移開、焦點離開時會呼叫 motion 的 controls.start() 停止動畫。
// 開了 cacheComponents，換頁時舊頁面會被隱藏（不是卸載），圖示的動畫控制先被標成「未掛載」，
// 之後才收到 focusout，motion 就在開發模式丟出這個錯誤。它只是停在已隱藏圖示上的動畫，
// 沒有任何影響（正式版不檢查），但開發模式會跳出錯誤畫面。
//
// 要比 Next.js 的錯誤畫面更早收到事件，所以用 <head> 裡的行內 script 註冊，只攔這一個訊息，
// 其他錯誤照常回報。
const HARMLESS =
  "controls.start() should only be called after a component has mounted";

export const iconAnimationGuardScript = `window.addEventListener("unhandledrejection", function (e) {
  var r = e.reason;
  if (r instanceof Error && r.message.indexOf(${JSON.stringify(HARMLESS)}) === 0) {
    e.preventDefault();
    e.stopImmediatePropagation();
  }
}, true);`;
