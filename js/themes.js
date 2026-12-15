(function(){
"use strict";

const API="/api/site-theme";
let currentTheme="default";

function createScene(){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer || layer.dataset.ready==="1") return;
    layer.dataset.ready="1";
    layer.innerHTML='<div class="misuki-christmas-lights" aria-hidden="true"></div>'+
        '<div class="misuki-christmas-snow" aria-hidden="true"></div>'+
        '<div class="misuki-christmas-scene" aria-hidden="true">'+
        '<div class="misuki-christmas-ground"></div>'+
        '<div class="misuki-christmas-house"><span class="misuki-christmas-window left"></span><span class="misuki-christmas-window right"></span><span class="misuki-christmas-door"></span></div>'+
        '<div class="misuki-christmas-snowman"><div class="misuki-snow-body"></div><span class="misuki-snow-face"></span><span class="misuki-snow-carrot"></span><span class="misuki-snow-scarf"></span><span class="misuki-snow-hat"></span></div>'+
        '</div>';

    const lights=layer.querySelector(".misuki-christmas-lights");
    for(let i=0;i<34;i++){
        const bulb=document.createElement("span");
        bulb.className="misuki-christmas-light";
        lights.appendChild(bulb);
    }

    const snow=layer.querySelector(".misuki-christmas-snow");
    const count=window.innerWidth<700?32:65;
    for(let i=0;i<count;i++){
        const flake=document.createElement("span");
        flake.className="misuki-snowflake";
        flake.textContent=i%3===0?"❅":(i%3===1?"❄":"❆");
        flake.style.left=(Math.random()*100)+"%";
        flake.style.fontSize=(Math.random()*4+9)+"px";
        flake.style.setProperty("--snow-duration",(Math.random()*8+8)+"s");
        flake.style.setProperty("--snow-delay",(Math.random()*-12)+"s");
        flake.style.setProperty("--snow-drift",(Math.random()*150-75)+"px");
        flake.style.setProperty("--snow-opacity",(Math.random()*.55+.3).toFixed(2));
        snow.appendChild(flake);
    }
}

let christmasBoundsFrame=0;

function updateChristmasSceneBounds(){
    if(christmasBoundsFrame) return;
    christmasBoundsFrame=window.requestAnimationFrame(()=>{
        christmasBoundsFrame=0;
        const layer=document.getElementById("misuki-theme-layer");
        const footer=document.querySelector("footer");
        if(!layer || !footer) return;

        const footerTop=footer.getBoundingClientRect().top;
        const viewportHeight=window.innerHeight;
        const visibleBottom=Math.max(0, Math.min(viewportHeight, footerTop));
        const clippedBottom=Math.max(0, viewportHeight-visibleBottom);
        const nextClip=`inset(0 0 ${clippedBottom}px 0)`;
        const scene=layer.querySelector(".misuki-christmas-scene");
        if(layer.style.clipPath!==nextClip){
            layer.style.clipPath=nextClip;
            layer.style.webkitClipPath=nextClip;
        }
        // The scene itself must sit on the footer's top edge, not merely be clipped by it.
        if(scene){
            const nextBottom=clippedBottom+"px";
            if(scene.style.bottom!==nextBottom){
                scene.style.bottom=nextBottom;
            }
        }
    });
}

const THEME_CLASSES=["newyear","valentines","carnival","easter","saojoao","halloween","christmas"];

function applyTheme(theme){
    const normalized=String(theme||"default").toLowerCase();
    currentTheme=normalized;
    for(const name of THEME_CLASSES){
        document.body.classList.toggle("theme-"+name,normalized===name);
    }
    if(normalized==="christmas"){
        createScene();
        updateChristmasSceneBounds();
    }
}

async function refreshTheme(){
    try{
        const response=await fetch(API,{cache:"no-store"});
        if(!response.ok) return;
        const data=await response.json();
        applyTheme(data.theme);
    }catch(_){}
}

function init(){
    refreshTheme();
    updateChristmasSceneBounds();
    window.addEventListener("scroll",updateChristmasSceneBounds,{passive:true});
    window.addEventListener("resize",updateChristmasSceneBounds);
    window.setInterval(refreshTheme,15000);
}

if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",init);
else init();
})();
