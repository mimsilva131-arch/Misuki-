(function(){
"use strict";

const API="/api/site-theme";
let currentTheme="default";

function createScene(){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer) return;

    // Build only the scene belonging to the active theme.
    // This prevents Christmas assets from ever being part of Halloween.
    layer.innerHTML="";
    layer.dataset.ready="1";

    if(currentTheme==="christmas"){
        layer.innerHTML=
            '<div class="misuki-christmas-lights" aria-hidden="true"></div>'+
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
        return;
    }

    if(["newyear","valentines","carnival","easter","saojoao"].includes(currentTheme)){
        const symbols={
            newyear:["✦","✧","★","🎆"],
            valentines:["♥","♡","❤","✦"],
            carnival:["🎭","✦","◆","✧"],
            easter:["🥚","✿","🐣","✦"],
            saojoao:["🎈","✦","🏮","✧"]
        }[currentTheme];
        layer.innerHTML='<div class="misuki-theme-particles" aria-hidden="true"></div><div class="misuki-theme-scene" aria-hidden="true"><div class="misuki-theme-orb"></div><div class="misuki-theme-ground"></div></div>';
        const particles=layer.querySelector(".misuki-theme-particles");
        const count=window.innerWidth<700?18:32;
        for(let i=0;i<count;i++){
            const item=document.createElement("span");
            item.className="misuki-theme-particle";
            item.textContent=symbols[i%symbols.length];
            item.style.left=(Math.random()*100)+"%";
            item.style.top=(Math.random()*78+5)+"%";
            item.style.setProperty("--particle-delay",(Math.random()*-8)+"s");
            item.style.setProperty("--particle-duration",(Math.random()*5+6)+"s");
            item.style.setProperty("--particle-drift",(Math.random()*80-40)+"px");
            particles.appendChild(item);
        }
        return;
    }

    if(currentTheme==="halloween"){
        layer.innerHTML=
            '<div class="misuki-halloween-rain" aria-hidden="true"></div>'+
            '<div class="misuki-halloween-bats" aria-hidden="true"></div>'+
            '<div class="misuki-halloween-scene" aria-hidden="true">'+
            '<div class="misuki-halloween-moon"></div>'+
            '<div class="misuki-halloween-house"><span class="window left"></span><span class="window right"></span><span class="door"><span class="misuki-halloween-ghost"></span></span></div>'+
            '<div class="misuki-halloween-pumpkins">'+
            '<span class="pumpkin small left"><span class="pumpkin-eye left"></span><span class="pumpkin-eye right"></span><span class="pumpkin-nose"></span><span class="pumpkin-mouth"></span></span>'+
            '<span class="pumpkin medium"><span class="pumpkin-eye left"></span><span class="pumpkin-eye right"></span><span class="pumpkin-nose"></span><span class="pumpkin-mouth"></span></span>'+
            '<span class="pumpkin small right"><span class="pumpkin-eye left"></span><span class="pumpkin-eye right"></span><span class="pumpkin-nose"></span><span class="pumpkin-mouth"></span></span>'+
            '</div>'+
            '<div class="misuki-halloween-fog" aria-hidden="true"><span></span><span></span><span></span></div>'+
            '<div class="misuki-halloween-ground"></div>'+
            '</div>'+
            '<div class="misuki-halloween-lightning" aria-hidden="true"></div>'+
            '<div class="misuki-halloween-jumpscare" aria-hidden="true"><div class="misuki-halloween-jumpscare-inner"><img src="/assets/images/halloween-jumpscare.png?v=13" alt="Misuki Halloween jumpscare"></div></div>';

        const rain=layer.querySelector(".misuki-halloween-rain");
        const rainCount=window.innerWidth<700?70:125;
        for(let i=0;i<rainCount;i++){
            const drop=document.createElement("span");
            drop.className="misuki-rain-drop";
            drop.style.left=(Math.random()*100)+"%";
            drop.style.setProperty("--rain-duration",(Math.random()*0.55+0.55)+"s");
            drop.style.setProperty("--rain-delay",(Math.random()*-1.6)+"s");
            drop.style.setProperty("--rain-length",(Math.random()*12+12)+"px");
            drop.style.setProperty("--rain-opacity",(Math.random()*.35+.3).toFixed(2));
            rain.appendChild(drop);
        }

        const bats=layer.querySelector(".misuki-halloween-bats");
        const batCount=window.innerWidth<700?5:8;
        for(let i=0;i<batCount;i++){
            const bat=document.createElement("span");
            bat.className="misuki-bat";
            bat.textContent="🦇";
            bat.style.left=(Math.random()*100)+"%";
            bat.style.top=(Math.random()*48+7)+"%";
            bat.style.setProperty("--bat-duration",(Math.random()*8+11)+"s");
            bat.style.setProperty("--bat-delay",(Math.random()*-14)+"s");
            bat.style.setProperty("--bat-scale",(Math.random()*.35+.7).toFixed(2));
            bat.style.setProperty("--bat-drift","0px");
            bats.appendChild(bat);
        }
    }
}
let halloweenTimer=0;
let halloweenStarted=false;

function startHalloweenEffects(){
    if(halloweenTimer) return;
    const scheduleLightning=(first=false)=>{
        const wait=first ? (Math.random()*700+700) : (Math.random()*2200+1800);
        halloweenTimer=window.setTimeout(()=>{
            halloweenTimer=0;
            if(currentTheme!=="halloween"){
                return;
            }
            halloweenStarted=true;
            triggerHalloweenLightning(Math.random()<0.65);
            scheduleLightning();
        },wait);
    };
    scheduleLightning(true);
}

function triggerHalloweenLightning(jumpscare){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer || currentTheme!=="halloween") return;
    layer.classList.remove("misuki-halloween-flash","misuki-halloween-jumpscare-active");
    void layer.offsetWidth;
    layer.classList.add("misuki-halloween-flash");
    // The lightning is temporary: after the flash the house must return
    // to its pure silhouette instead of staying illuminated.
    window.setTimeout(()=>{
        layer.classList.remove("misuki-halloween-flash");
    },820);
    if(jumpscare){
        window.setTimeout(()=>{
            if(currentTheme==="halloween"){
                layer.classList.add("misuki-halloween-jumpscare-active");
                window.setTimeout(()=>layer.classList.remove("misuki-halloween-jumpscare-active"),420);
            }
        },125);
    }
    if(Math.random()<0.62){
        window.setTimeout(()=>{
            if(currentTheme!=="halloween") return;
            const ghost=layer.querySelector(".misuki-halloween-ghost");
            if(!ghost) return;
            ghost.classList.add("is-visible");
            window.setTimeout(()=>ghost.classList.remove("is-visible"),1500);
        },420);
    }
}

const THEME_CLASSES=["newyear","valentines","carnival","easter","saojoao","halloween","christmas"];

const FESTIVE_BRANDING={
    newyear:"festive-newyear.svg",
    valentines:"festive-valentines.svg",
    carnival:"festive-carnival.svg",
    easter:"festive-easter.svg",
    halloween:"festive-halloween.svg",
    christmas:"festive-christmas.svg",
    saojoao:"festive-saojoao.svg"
};

function updateFestiveBranding(){
    const file=FESTIVE_BRANDING[currentTheme]||"";
    const hero=document.querySelector(".hero-icon");
    const version="v=15";

    if(hero){
        const image=hero.querySelector("img");
        if(file){
            const asset="/assets/images/"+file+"?"+version;
            hero.classList.add("misuki-festive-logo");
            hero.style.setProperty("--misuki-festive-logo",'url("'+asset+'")');
            if(image){
                image.src=asset;
                image.removeAttribute("srcset");
                image.style.opacity="1";
                image.style.visibility="visible";
            }
        }else{
            hero.classList.remove("misuki-festive-logo");
            hero.style.removeProperty("--misuki-festive-logo");
            if(image){
                image.src="/assets/images/icon.png?v=15";
                image.removeAttribute("srcset");
                image.style.opacity="1";
                image.style.visibility="visible";
            }
        }
    }

    // The favicon follows the ACTIVE festive theme.
    // When no festive theme is active, always return to the original Misuki icon.
    const faviconFile = FESTIVE_BRANDING[currentTheme] || "favicon.png";
    const faviconType = faviconFile.endsWith(".webp") ? "image/webp" : (
        faviconFile.endsWith(".svg") ? "image/svg+xml" : "image/png"
    );
    // Use the dynamic /favicon.ico endpoint so browsers and installed PWAs
    // receive the same active theme favicon. The theme query prevents stale
    // browser favicon caching when switching themes.
    const faviconHref = "/favicon.ico?theme=" + encodeURIComponent(currentTheme) + "&v=15";

    let iconLinks = document.querySelectorAll('link[rel="icon"],link[rel="shortcut icon"]');
    if(!iconLinks.length){
        const link=document.createElement("link");
        link.rel="icon";
        document.head.appendChild(link);
        iconLinks=document.querySelectorAll('link[rel="icon"]');
    }
    iconLinks.forEach(link=>{
        link.setAttribute("href", faviconHref);
        link.setAttribute("type", faviconType);
    });
}
function updateChristmasSceneBounds(){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer) return;

    const viewportHeight=(window.visualViewport&&window.visualViewport.height)||window.innerHeight;
    // The decorative layer must occupy only the visible viewport area
    // above the footer. Never let a fixed theme scene render underneath it.
    const visualOffsetTop=(window.visualViewport&&window.visualViewport.offsetTop)||0;
    const visibleHeight=(window.visualViewport&&window.visualViewport.height)||window.innerHeight;
    const footer=document.querySelector("footer");
    let footerTop=visibleHeight;
    if(footer){
        const rect=footer.getBoundingClientRect();
        if(rect.top > visualOffsetTop && rect.top < visualOffsetTop+visibleHeight){
            footerTop=rect.top-visualOffsetTop;
        }
    }
    const sceneHeight=Math.max(0,Math.min(visibleHeight,footerTop));
    layer.style.top="0px";
    layer.style.bottom="auto";
    layer.style.height=Math.round(sceneHeight)+"px";
    layer.style.setProperty("--misuki-viewport-height",Math.round(visibleHeight)+"px");
    layer.style.setProperty("--misuki-scene-bottom","0px");
    layer.style.setProperty("--misuki-scene-height",Math.round(sceneHeight)+"px");
}

function applyTheme(theme){
    const normalized=String(theme||"default").toLowerCase();
    const previousTheme=currentTheme;
    currentTheme=normalized;
    if(previousTheme==="halloween" && normalized!=="halloween" && halloweenTimer){
        window.clearTimeout(halloweenTimer);
        halloweenTimer=0;
    }
    for(const name of THEME_CLASSES){
        document.body.classList.toggle("theme-"+name,normalized===name);
    }
    updateFestiveBranding();
    // Always rebuild/clear the decorative layer after a theme refresh.
    // This is important when a festive theme changes back to default:
    // no old Christmas/Halloween DOM or effects may remain on the site.
    createScene();
    updateChristmasSceneBounds();
    if(normalized==="halloween"){
        startHalloweenEffects();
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
    if(window.visualViewport){
        window.visualViewport.addEventListener("resize",updateChristmasSceneBounds,{passive:true});
        window.visualViewport.addEventListener("scroll",updateChristmasSceneBounds,{passive:true});
    }
    window.setInterval(refreshTheme,15000);
}

if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",init);
else init();
})();
