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
        const mobile=window.innerWidth<700;
        const bursts=mobile?4:8;
        const huePalette=[
            "#ffd45e","#8eb2ff","#ff718e","#fff1b0",
            "#7ee8fa","#f6f7ff","#ff9f4a","#b99cff"
        ];

        for(let i=0;i<bursts;i++){
            const burst=document.createElement("span");
            burst.className="misuki-newyear-burst";

            const burstTop=9+Math.random()*47;
            const burstLeft=7+Math.random()*86;
            const burstDuration=5.8+Math.random()*2.9;
            const launchRatio=.31+Math.random()*.11;
            const burstColor=huePalette[Math.floor(Math.random()*huePalette.length)];
            const burstSize=(mobile ? .74 : .92)+Math.random()*.52;
            const intensity=.72+Math.random()*.28;

            burst.style.left=burstLeft.toFixed(2)+"%";
            burst.style.top=burstTop.toFixed(2)+"%";
            burst.style.setProperty("--burst-delay",(Math.random()*5.4-5.4).toFixed(2)+"s");
            burst.style.setProperty("--burst-duration",burstDuration.toFixed(2)+"s");
            burst.style.setProperty("--launch-ratio",launchRatio.toFixed(3));
            burst.style.setProperty("--launch-travel",Math.max(.08,1-(burstTop/100)).toFixed(3));
            burst.style.setProperty("--launch-trail-factor",Math.max(.08,1-(burstTop/100)-.015).toFixed(3));
            burst.style.setProperty("--firework-color",burstColor);
            burst.style.setProperty("--firework-intensity",intensity.toFixed(2));
            burst.style.setProperty("--burst-scale",burstSize.toFixed(2));

            /*
             * One complete cycle is deliberately staged:
             * 1) rocket/trail rises;
             * 2) the trail retracts from bottom to top;
             * 3) the bright core/ball flashes;
             * 4) sparks leave the core, curve down under gravity and fade.
             */
            const rayCount=mobile?18+Math.floor(Math.random()*5):24+Math.floor(Math.random()*7);
            for(let r=0;r<rayCount;r++){
                const ray=document.createElement("span");
                ray.className="misuki-newyear-ray";
                const angle=(360/rayCount)*r+(Math.random()*5-2.5);
                const length=(mobile?35:50)+Math.random()*(mobile?45:82);
                ray.style.setProperty("--ray-angle",angle.toFixed(2)+"deg");
                ray.style.setProperty("--ray-length",length.toFixed(1)+"px");
                ray.style.setProperty("--ray-width",(Math.random()<.84?1.35+Math.random()*.75:2.2+Math.random()*1.1)+"px");
                ray.style.setProperty("--spark-size",(Math.random()*2.4+2.4).toFixed(1)+"px");
                ray.style.setProperty("--ray-color",huePalette[Math.floor(Math.random()*huePalette.length)]);
                ray.style.setProperty("--ray-delay",(Math.random()*.16).toFixed(3)+"s");
                ray.style.setProperty("--ray-fade",(0.82+Math.random()*.72).toFixed(2));
                burst.appendChild(ray);
            }

            const fineCount=mobile?12+Math.floor(Math.random()*5):18+Math.floor(Math.random()*7);
            for(let r=0;r<fineCount;r++){
                const spark=document.createElement("span");
                spark.className="misuki-newyear-fine-ray";
                const angle=Math.random()*360;
                const length=(mobile?24:36)+Math.random()*(mobile?34:58);
                spark.style.setProperty("--ray-angle",angle.toFixed(2)+"deg");
                spark.style.setProperty("--ray-length",length.toFixed(1)+"px");
                spark.style.setProperty("--spark-size",(Math.random()*1.8+1.6).toFixed(1)+"px");
                spark.style.setProperty("--ray-color",huePalette[Math.floor(Math.random()*huePalette.length)]);
                spark.style.setProperty("--ray-delay",(0.08+Math.random()*.28).toFixed(3)+"s");
                burst.appendChild(spark);
            }

            /*
             * Fine particles start exactly at the exploding core. Their
             * second/third positions are generated independently so every
             * particle has its own direction, speed, distance and fall.
             */
            const particleCount=mobile?12+Math.floor(Math.random()*5):18+Math.floor(Math.random()*7);
            for(let p=0;p<particleCount;p++){
                const particle=document.createElement("span");
                particle.className="misuki-newyear-particle";

                const angle=Math.random()*Math.PI*2;
                // Realistic shell-star physics: an initial radial velocity is
                // progressively bent downward by gravity.  The positions below
                // are samples of x=vx*t and y=vy*t+0.5*g*t², rather than a
                // straight random path, so every burning star follows a real
                // ballistic arc after the shell breaks.
                const speed=(mobile?105:145)+Math.random()*(mobile?95:150);
                const vx=Math.cos(angle)*speed;
                const vy=Math.sin(angle)*speed;
                const gravity=70+Math.random()*55;
                const t1=.22+Math.random()*.08;
                const t2=.48+Math.random()*.12;
                const t3=.78+Math.random()*.16;
                const ballistic=(t)=>({x:vx*t,y:vy*t+0.5*gravity*t*t});
                const a1=ballistic(t1), a2=ballistic(t2), a3=ballistic(t3);
                const x1=a1.x, y1=a1.y;
                const x2=a2.x, y2=a2.y;
                const x3=a3.x, y3=a3.y;
                const particleDuration=.9+Math.random()*1.15;
                const particleDelay=.03+Math.random()*.34;

                particle.style.setProperty("--p-x1",x1.toFixed(1)+"px");
                particle.style.setProperty("--p-y1",y1.toFixed(1)+"px");
                particle.style.setProperty("--p-x2",x2.toFixed(1)+"px");
                particle.style.setProperty("--p-y2",y2.toFixed(1)+"px");
                particle.style.setProperty("--p-x3",x3.toFixed(1)+"px");
                particle.style.setProperty("--p-y3",y3.toFixed(1)+"px");
                particle.style.setProperty("--particle-duration",particleDuration.toFixed(2)+"s");
                particle.style.setProperty("--particle-delay",(particleDelay).toFixed(2)+"s");
                particle.style.setProperty("--particle-size",(Math.random()*2.4+1.4).toFixed(1)+"px");
                particle.style.setProperty("--particle-color",huePalette[Math.floor(Math.random()*huePalette.length)]);
                particle.style.setProperty("--particle-blink",(Math.random()*.28).toFixed(2));
                burst.appendChild(particle);
            }

            const launchHead=document.createElement("span");
            launchHead.className="misuki-newyear-launch-head";
            burst.appendChild(launchHead);

            const spill=document.createElement("span");
            spill.className="misuki-newyear-light-spill";
            spill.style.setProperty("--spill-color",burstColor);
            spill.style.setProperty("--spill-size",(120+Math.random()*210).toFixed(0)+"px");
            spill.style.setProperty("--spill-strength",(0.28+intensity*.36).toFixed(2));
                        spill.style.left=burstLeft.toFixed(2)+"%";
            spill.style.top=burstTop.toFixed(2)+"%";
            fireworks.appendChild(spill);

            fireworks.appendChild(burst);
        }

        const crowd=document.createElement("div");
        crowd.className="misuki-newyear-crowd";
        crowd.innerHTML=
            '<div class="misuki-newyear-sea"></div>'+
            '<div class="misuki-newyear-boats"><i></i><i></i><i></i></div>'+
            '<div class="misuki-newyear-railing"><span></span><span></span><span></span><span></span><span></span><span></span><span></span><span></span></div>'+
            '<div class="misuki-newyear-people"></div>';
        layer.querySelector(".misuki-newyear-scene").appendChild(crowd);

        const people=crowd.querySelector(".misuki-newyear-people");
        const objects=["phone","bottle","flag","phone","none","cup","none","phone"];
        const count=mobile?6:9;
        for(let p=0;p<count;p++){
            const person=document.createElement("span");
            person.className="misuki-newyear-person";
            person.style.left=(3+p*(94/(count-1))+Math.random()*2.5-1.25)+"%";
            person.style.setProperty("--person-scale",(mobile ? .66 : .78)+Math.random()*.32);
            person.style.setProperty("--person-width",(0.86+Math.random()*.28).toFixed(2));
            person.style.setProperty("--person-head-scale",(0.90+Math.random()*.18).toFixed(2));
            person.style.setProperty("--person-delay",(Math.random()*1.5).toFixed(2)+"s");
            person.innerHTML=
                '<i class="person-head"></i>'+
                '<i class="person-hair"></i>'+
                '<i class="person-neck"></i>'+
                '<i class="person-body"></i>'+
                '<i class="person-arm left"></i><i class="person-arm right"></i>'+
                '<i class="person-leg left"></i><i class="person-leg right"></i>'+
                '<i class="person-object '+objects[p%objects.length]+'"></i>';
            people.appendChild(person);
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
function startHalloweenEffects(){
    if(halloweenTimer) return;
    const scheduleLightning=(first=false)=>{
        const wait=first ? (Math.random()*700+700) : (Math.random()*2200+1800);
        halloweenTimer=window.setTimeout(()=>{
            halloweenTimer=0;
            if(currentTheme!=="halloween") return;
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

function updateFestiveBranding(){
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
    const faviconVersion="v=25-"+encodeURIComponent(currentTheme||"default");
    const faviconHref=faviconPath+"?"+faviconVersion;
    const setFavicon=(href)=>{
        document.querySelectorAll('link[rel="icon"],link[rel="shortcut icon"]').forEach(link=>link.remove());
        const mimeType=faviconMime[currentTheme]||"image/png";
        const icon=document.createElement("link");
        icon.rel="icon"; icon.type=mimeType; icon.href=href; document.head.appendChild(icon);
        const shortcut=document.createElement("link");
        shortcut.rel="shortcut icon"; shortcut.type=mimeType; shortcut.href=href; document.head.appendChild(shortcut);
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
        let footerTop=Infinity;
        if(footer){
            const rect=footer.getBoundingClientRect();
            if(Number.isFinite(rect.top)) footerTop=rect.top;
        }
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
    });
}
function applyTheme(theme){
    const allowed=["default"].concat(THEME_CLASSES);
    const normalizedRaw=String(theme||"default").trim().toLowerCase();
    const normalized=allowed.includes(normalizedRaw)?normalizedRaw:"default";
    const previousTheme=currentTheme;
    currentTheme=normalized;
    if(previousTheme==="halloween"&&normalized!=="halloween"&&halloweenTimer){
        window.clearTimeout(halloweenTimer); halloweenTimer=0;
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
        const serverTheme=String(data && data.theme || "").trim().toLowerCase();
        const allowed=["default"].concat(THEME_CLASSES);
        /*
         * Never turn a valid server-rendered theme off because the API returned
         * an incomplete/malformed payload. The body class is our first-load
         * fallback, while a valid API theme remains authoritative.
         */
        if(!allowed.includes(serverTheme)) return;
        applyTheme(serverTheme);
    }catch(_){
        /* Keep the already-rendered theme if the API is temporarily unavailable. */
    }
}
function init(){
    const initialTheme=THEME_CLASSES.find(name=>document.body.classList.contains("theme-"+name))||"default";
    applyTheme(initialTheme);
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