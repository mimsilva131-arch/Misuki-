(function(){
"use strict";

const API="/api/site-theme";
let currentTheme="default";

function createScene(){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer) return;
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

    if(currentTheme==="newyear"){
        layer.innerHTML=
            '<div class="misuki-newyear-sky" aria-hidden="true"></div>'+
            '<div class="misuki-newyear-fireworks" aria-hidden="true"></div>'+
            '<div class="misuki-newyear-confetti" aria-hidden="true"></div>'+
            '<div class="misuki-newyear-scene" aria-hidden="true">'+
            '<div class="misuki-newyear-glow"></div>'+
            '<div class="misuki-newyear-year">2027</div>'+
            '<div class="misuki-newyear-ground"></div>'+
            '</div>';

        const fireworks=layer.querySelector(".misuki-newyear-fireworks");
        const bursts=window.innerWidth<700?5:8;
        for(let i=0;i<bursts;i++){
            const burst=document.createElement("span");
            burst.className="misuki-newyear-burst";
            burst.style.left=(10+Math.random()*80)+"%";
            burst.style.top=(8+Math.random()*42)+"%";
            burst.style.setProperty("--burst-delay",(Math.random()*4-4)+"s");
            burst.style.setProperty("--burst-duration",(Math.random()*1.15+4.7)+"s");
            const launchTravel=window.innerWidth<700 ? (0.50+Math.random()*0.10) : (0.52+Math.random()*0.10);
            burst.style.setProperty("--launch-travel",launchTravel.toFixed(3));
            burst.style.setProperty("--launch-trail-factor",Math.max(0.82,launchTravel-0.02).toFixed(3));

            // A real firework is made of many independent burning stars:
            // each ray gets its own angle, length, colour and slight fall.
            const rayCount=window.innerWidth<700 ? 18 : 28;
            const huePalette=["#ffd45e","#8eb2ff","#ff718e","#fff1b0"];
            for(let r=0;r<rayCount;r++){
                const ray=document.createElement("span");
                ray.className="misuki-newyear-ray";
                const angle=(360/rayCount)*r+(Math.random()*5-2.5);
                const length=(window.innerWidth<700?34:48)+Math.random()*(window.innerWidth<700?34:62);
                const radians=angle*Math.PI/180;
                const dx=Math.sin(radians)*length;
                const dy=-Math.cos(radians)*length;
                const dx2=dx*1.12;
                const dy2=dy+Math.max(7,length*.18);
                ray.style.setProperty("--ray-angle",angle.toFixed(2)+"deg");
                ray.style.setProperty("--ray-length",length.toFixed(1)+"px");
                ray.style.setProperty("--ray-width",(Math.random()<.78?2:3)+"px");
                ray.style.setProperty("--spark-size",(Math.random()*2.2+3).toFixed(1)+"px");
                ray.style.setProperty("--ray-color",huePalette[Math.floor(Math.random()*huePalette.length)]);
                ray.style.setProperty("--dx",dx.toFixed(1)+"px");
                ray.style.setProperty("--dy",dy.toFixed(1)+"px");
                ray.style.setProperty("--dx2",dx2.toFixed(1)+"px");
                ray.style.setProperty("--dy2",dy2.toFixed(1)+"px");
                ray.style.setProperty("--ray-delay",(Math.random()*.035).toFixed(3)+"s");
                burst.appendChild(ray);
            }
            fireworks.appendChild(burst);
        }

        const confetti=layer.querySelector(".misuki-newyear-confetti");
        const count=window.innerWidth<700?28:55;
        const shapes=["◆","✦","•","✧","★"];
        for(let i=0;i<count;i++){
            const item=document.createElement("span");
            item.className="misuki-newyear-confetti-piece";
            item.textContent=shapes[i%shapes.length];
            item.style.left=(Math.random()*100)+"%";
            item.style.top=(-5-Math.random()*30)+"%";
            item.style.setProperty("--confetti-delay",(Math.random()*-8)+"s");
            item.style.setProperty("--confetti-duration",(Math.random()*5+6)+"s");
            item.style.setProperty("--confetti-drift",(Math.random()*120-60)+"px");
            item.style.setProperty("--confetti-rotate",(Math.random()*540-270)+"deg");
            confetti.appendChild(item);
        }
        return;
    }

    if(["valentines","carnival","easter","saojoao"].includes(currentTheme)){
        const symbols={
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
            if(currentTheme!=="halloween") return;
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
    window.setTimeout(()=>layer.classList.remove("misuki-halloween-flash"),820);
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
    // The central Misuki logo is NEVER replaced by festive artwork.
    // Festive artwork belongs exclusively to the browser favicon.
    const hero=document.querySelector(".hero-icon");
    if(hero){
        hero.classList.remove("misuki-festive-logo");
        hero.style.removeProperty("--misuki-festive-logo");
        const image=hero.querySelector("img");
        if(image){
            image.src="/assets/images/icon.png?v=19";
            image.removeAttribute("srcset");
            image.style.opacity="1";
            image.style.visibility="visible";
        }
    }

    const faviconFiles={
        default:"/assets/images/favicon.png",
        newyear:"/assets/images/festive-newyear.svg",
        valentines:"/assets/images/festive-valentines.svg",
        carnival:"/assets/images/festive-carnival.svg",
        easter:"/assets/images/festive-easter.svg",
        halloween:"/assets/images/festive-halloween.svg",
        christmas:"/assets/images/festive-christmas.svg",
        saojoao:"/assets/images/festive-saojoao.svg"
    };
    const faviconMime={
        default:"image/png",
        newyear:"image/svg+xml",
        valentines:"image/svg+xml",
        carnival:"image/svg+xml",
        easter:"image/svg+xml",
        halloween:"image/svg+xml",
        christmas:"image/svg+xml",
        saojoao:"image/svg+xml"
    };
    const faviconPath=faviconFiles[currentTheme]||faviconFiles.default;
    const faviconVersion="v=24-"+encodeURIComponent(currentTheme||"default");
    const faviconHref=faviconPath+"?"+faviconVersion;
    const setFavicon=(href)=>{
        document.querySelectorAll('link[rel="icon"],link[rel="shortcut icon"]').forEach(link=>link.remove());
        const mimeType=faviconMime[currentTheme]||"image/png";
        const icon=document.createElement("link");
        icon.rel="icon";
        icon.type=mimeType;
        icon.href=href;
        document.head.appendChild(icon);
        const shortcut=document.createElement("link");
        shortcut.rel="shortcut icon";
        shortcut.type=mimeType;
        shortcut.href=href;
        document.head.appendChild(shortcut);
    };
    setFavicon(faviconHref);
}

let viewportBoundsFrame=0;
let lastThemeViewportHeight=-1;
function updateThemeViewport(){
    if(viewportBoundsFrame) return;
    viewportBoundsFrame=window.requestAnimationFrame(()=>{
        viewportBoundsFrame=0;
        const layer=document.getElementById("misuki-theme-layer");
        if(!layer) return;

        const vv=window.visualViewport;
        const viewportHeight=vv ? vv.height : window.innerHeight;
        const footer=document.querySelector("footer");

        // getBoundingClientRect() is already relative to the visible viewport.
        // Do not mix it with visualViewport.offsetTop: doing so can double-count
        // the mobile browser's visual-viewport offset and make the scene jump.
        let footerTop=Infinity;
        if(footer){
            const rect=footer.getBoundingClientRect();
            if(Number.isFinite(rect.top)) footerTop=rect.top;
        }

        // The theme layer is a fixed, hard clipping boundary. Its bottom is
        // exactly the footer's visible top whenever the footer is on-screen;
        // otherwise it fills the whole visible viewport.
        let sceneHeight=Math.min(viewportHeight,footerTop);
        sceneHeight=Math.max(0,sceneHeight);

        const roundedHeight=Math.round(sceneHeight*10)/10;
        const roundedViewport=Math.round(viewportHeight*10)/10;

        if(Math.abs(roundedHeight-lastThemeViewportHeight)>0.05){
            lastThemeViewportHeight=roundedHeight;
            layer.style.height=roundedHeight+"px";
        }
        layer.style.top="0px";
        layer.style.bottom="auto";
        layer.style.setProperty("--misuki-viewport-height",roundedViewport+"px");
        layer.style.setProperty("--misuki-scene-height",roundedHeight+"px");
        layer.style.setProperty("--misuki-scene-height-px",roundedHeight+"px");
        layer.style.setProperty("--misuki-scene-height",roundedHeight+"px");
        layer.style.setProperty("--misuki-scene-height-px",roundedHeight+"px");
    });
}
function applyTheme(theme){
    const normalized=String(theme||"default").toLowerCase();
    const previousTheme=currentTheme;
    currentTheme=normalized;
    if(previousTheme==="halloween" && normalized!=="halloween" && halloweenTimer){
        window.clearTimeout(halloweenTimer);
        halloweenTimer=0;
    }
    for(const name of THEME_CLASSES) document.body.classList.toggle("theme-"+name,normalized===name);
    updateFestiveBranding();
    createScene();
    updateThemeViewport();
    if(normalized==="halloween") startHalloweenEffects();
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
    window.addEventListener("scroll",updateThemeViewport,{passive:true});
    window.addEventListener("resize",updateThemeViewport,{passive:true});
    if(window.visualViewport){
        window.visualViewport.addEventListener("resize",updateThemeViewport,{passive:true});
        window.visualViewport.addEventListener("scroll",updateThemeViewport,{passive:true});
    }
    window.setInterval(refreshTheme,15000);
}

if(document.readyState==="loading") document.addEventListener("DOMContentLoaded",init);
else init();
})();