import{S as e,h as t,m as n,o as r,y as i}from"./index-Cy1CpqGu.js";import{t as a}from"./gsap-C7T3zGHW.js";import{t as o}from"./animate-CGzqxBGD.js";import{n as s}from"./animation-olhvF3Kt.js";var c=e(i(),1);function l(e){return a.fromTo(e,{yPercent:30,opacity:0,clipPath:`inset(100% 0% 0% 0% round 20px)`},{yPercent:0,opacity:1,clipPath:`inset(0% 0% 0% 0% round 20px)`,duration:1.1,ease:`expo.out`})}function u(e){return o(e,{transform:[`translateY(30%)`,`translateY(0%)`],opacity:[0,1],clipPath:[`inset(100% 0% 0% 0% round 20px)`,`inset(0% 0% 0% 0% round 20px)`]},{duration:1.1,ease:[.16,1,.3,1]})}function d(e){return s(e,{translateY:[`30%`,`0%`],opacity:[0,1],clipPath:[`inset(100% 0% 0% 0% round 20px)`,`inset(0% 0% 0% 0% round 20px)`],duration:1100,ease:`outExpo`})}var f=`import { gsap } from "gsap";

export function revealGsap(card: HTMLElement) {
  return gsap.fromTo(
    card,
    { yPercent: 30, opacity: 0, clipPath: "inset(100% 0% 0% 0% round 20px)" },
    { yPercent: 0, opacity: 1, clipPath: "inset(0% 0% 0% 0% round 20px)", duration: 1.1, ease: "expo.out" },
  );
}
`,p=`import { animate } from "motion";

export function revealMotion(card: HTMLElement) {
  return animate(
    card,
    {
      transform: ["translateY(30%)", "translateY(0%)"],
      opacity: [0, 1],
      clipPath: ["inset(100% 0% 0% 0% round 20px)", "inset(0% 0% 0% 0% round 20px)"],
    },
    { duration: 1.1, ease: [0.16, 1, 0.3, 1] },
  );
}
`,m=`import { animate } from "animejs";

export function revealAnime(card: HTMLElement) {
  return animate(card, {
    translateY: ["30%", "0%"],
    opacity: [0, 1],
    clipPath: ["inset(100% 0% 0% 0% round 20px)", "inset(0% 0% 0% 0% round 20px)"],
    duration: 1100,
    ease: "outExpo",
  });
}
`,h=`/* Plain CSS: toggle .play on the card (remove, force reflow, add) to replay. */
.pg-css-card.play {
  animation: reveal 1.1s cubic-bezier(0.16, 1, 0.3, 1) both;
}

@keyframes reveal {
  from {
    transform: translateY(30%);
    opacity: 0;
    clip-path: inset(100% 0% 0% 0% round 20px);
  }
  to {
    transform: translateY(0%);
    opacity: 1;
    clip-path: inset(0% 0% 0% 0% round 20px);
  }
}
`,g=t(),_=[{id:`gsap`,lib:`GSAP`,src:f,run:e=>void l(e)},{id:`motion`,lib:`Motion`,src:p,run:e=>void u(e)},{id:`anime`,lib:`Anime.js`,src:m,run:e=>void d(e)},{id:`css`,lib:`plain CSS`,src:h,run:e=>{e.classList.remove(`play`),e.offsetWidth,e.classList.add(`play`)}}];function v(){return(0,g.jsxs)(`section`,{className:`pg sec`,"aria-labelledby":`pg-title`,children:[(0,g.jsx)(r,{index:`08`,tag:`GSAP · Motion · Anime.js · CSS`,title:(0,g.jsx)(`span`,{id:`pg-title`,children:`Same reveal. Four engines.`}),children:`One card reveal with an expo ease, written four ways. Replay each and read the exact code that runs.`}),(0,g.jsx)(`div`,{className:`pg-grid`,children:_.map(e=>(0,g.jsx)(y,{lane:e},e.id))})]})}function y({lane:e}){let t=(0,c.useRef)(null);return(0,g.jsxs)(`article`,{className:`pg-lane card`,"aria-label":`${e.lib} version`,children:[(0,g.jsxs)(`div`,{className:`pg-top`,children:[(0,g.jsxs)(`span`,{className:`lib-tag mono pg-lib`,children:[(0,g.jsx)(`span`,{className:`lib-dot`,"aria-hidden":`true`}),e.lib]}),(0,g.jsxs)(`button`,{type:`button`,className:`pill pill-ghost pill-sm`,onClick:()=>{t.current&&!n()&&e.run(t.current)},children:[`Replay `,(0,g.jsxs)(`span`,{className:`sr-only`,children:[e.lib,` reveal`]})]})]}),(0,g.jsx)(`div`,{className:`pg-stage`,children:(0,g.jsxs)(`div`,{ref:t,className:`pg-card${e.id===`css`?` pg-css-card`:``}`,children:[(0,g.jsx)(`span`,{className:`mono`,children:`Fix mistakes`}),(0,g.jsx)(`span`,{className:`sb`,style:{width:`70%`}}),(0,g.jsx)(`span`,{className:`sb sb-accent`,style:{width:`42%`}})]})}),(0,g.jsx)(`pre`,{className:`pg-code mono`,tabIndex:0,"aria-label":`${e.lib} source code`,children:(0,g.jsx)(`code`,{children:e.src.trim()})})]})}export{v as default};