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
            '<canvas class="misuki-newyear-canvas" aria-hidden="true"></canvas>'+
            '<div class="misuki-newyear-scene" aria-hidden="true">'+
            '<div class="misuki-newyear-glow"></div>'+
            '<div class="misuki-newyear-year">2027</div>'+
            '<div class="misuki-newyear-ground"></div>'+
            '</div>';

        const canvas=layer.querySelector(".misuki-newyear-canvas");
        const ctx=canvas.getContext("2d");
        const mobile=window.innerWidth<700;
        const palette=["#ffd45e","#8eb2ff","#ff718e","#fff1b0","#7ee8fa","#f6f7ff","#ff9f4a","#b99cff"];
        const people=[];
        const fireworks=[];
        let raf=0;
        let last=performance.now();
        let nextLaunch=0;

        const resize=()=>{
            const dpr=Math.min(window.devicePixelRatio||1,2);
            const w=Math.max(1,layer.clientWidth);
            const h=Math.max(1,layer.clientHeight);
            canvas.width=Math.round(w*dpr);
            canvas.height=Math.round(h*dpr);
            canvas.style.width=w+"px";
            canvas.style.height=h+"px";
            ctx.setTransform(dpr,0,0,dpr,0,0);
        };
        resize();

        const rand=(a,b)=>a+Math.random()*(b-a);
        const choose=a=>a[Math.floor(Math.random()*a.length)];

        function makePeople(){
            const count=mobile?9:15;
            for(let i=0;i<count;i++){
                people.push({
                    x:rand(-20,canvas.clientWidth+20),
                    scale:rand(mobile?.62:.72,mobile? .9:1.16),
                    lean:rand(-.055,.055),
                    height:rand(.9,1.12),
                    shoulder:rand(.88,1.14),
                    pose:Math.random(),
                    armPose:Math.random(),
                    phone:Math.random()<.22,
                    foreground:Math.random()<.28
                });
            }
            people.sort((a,b)=>a.scale-b.scale);
        }

        function makeFirework(){
            const w=canvas.clientWidth,h=canvas.clientHeight;
            const targetY=rand(h*.12,h*.52);
            const startX=rand(w*.08,w*.92);
            const targetX=startX+rand(-w*.16,w*.16);
            const launchDuration=rand(650,1050);
            const retractDuration=rand(130,220);
            const shellDelay=rand(40,90);
            const color=choose(palette);
            const count=mobile?rand(48,72):rand(72,112);
            const sparks=[];
            const shellType=Math.random();
            for(let i=0;i<count;i++){
                const angle=Math.random()*Math.PI*2;
                let speed=rand(mobile?120:155,mobile?235:315);
                if(shellType<.18) speed*=rand(.72,1.02);
                const gravity=rand(85,145);
                sparks.push({
                    angle,speed,
                    vx:Math.cos(angle)*speed,
                    vy:Math.sin(angle)*speed,
                    gravity,
                    size:rand(.75,2.25),
                    color:Math.random()<.76?color:choose(palette),
                    life:rand(.8,1.65),
                    delay:rand(0,.075),
                    twinkle:rand(0,8),
                    drag:rand(.985,.998)
                });
            }
            fireworks.push({
                x:startX,y:h+18,targetX,targetY,
                startX,startY:h+18,
                launchDuration,retractDuration,shellDelay,
                age:0,phase:"launch",color,
                trail:[],
                sparks,
                flash:0,
                shellType
            });
        }

        function drawPerson(p,light){
            const x=p.x, base=canvas.clientHeight+10;
            const s=p.scale, H=132*p.height*s, w=34*p.shoulder*s;
            ctx.save();
            ctx.translate(x,base);
            ctx.rotate(p.lean);
            const glow=Math.min(.26,light*.22);
            ctx.fillStyle="rgba(255,215,135,"+(.015+glow*.42)+")";
            ctx.shadowBlur=light*14;
            ctx.shadowColor="rgba(255,204,100,.9)";

            // Organic human silhouette: head, neck, curved torso, articulated arms and legs.
            ctx.beginPath();
            ctx.arc(0,-H+13*s,9*s,0,Math.PI*2);
            ctx.fill();
            ctx.fillStyle="#020306";
            ctx.shadowBlur=0;
            ctx.beginPath();
            ctx.roundRect(-5*s,-H+22*s,10*s,11*s,3*s);
            ctx.fill();

            const shoulderY=-H+31*s;
            const hipY=-H+88*s;
            ctx.beginPath();
            ctx.moveTo(-w*.38,shoulderY);
            ctx.quadraticCurveTo(-w*.55,-H+55*s,-w*.30,hipY);
            ctx.quadraticCurveTo(0,hipY+7*s,w*.30,hipY);
            ctx.quadraticCurveTo(w*.55,-H+55*s,w*.38,shoulderY);
            ctx.quadraticCurveTo(0,-H+25*s,-w*.38,shoulderY);
            ctx.fill();

            const armL=p.armPose<.34?-58:(p.armPose<.67?18:42);
            const armR=p.pose<.3?62:(p.pose<.62?-24:-58);
            ctx.lineCap="round";
            ctx.lineWidth=Math.max(5,6*s);
            ctx.strokeStyle="#020306";
            ctx.beginPath();
            ctx.moveTo(-w*.34,shoulderY+5*s);
            ctx.lineTo(-w*.58,shoulderY+31*s);
            ctx.lineTo(-w*.48+Math.sin(armL*Math.PI/180)*18*s,shoulderY+54*s+Math.cos(armL*Math.PI/180)*8*s);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(w*.34,shoulderY+5*s);
            ctx.lineTo(w*.58,shoulderY+30*s);
            ctx.lineTo(w*.48+Math.sin(armR*Math.PI/180)*18*s,shoulderY+53*s+Math.cos(armR*Math.PI/180)*8*s);
            ctx.stroke();

            ctx.lineWidth=Math.max(6,7*s);
            ctx.beginPath();
            ctx.moveTo(-w*.17,hipY);
            ctx.lineTo(-w*.20,-8*s);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(w*.17,hipY);
            ctx.lineTo(w*.21,-8*s);
            ctx.stroke();

            if(p.phone){
                ctx.fillStyle="rgba(255,244,190,"+Math.max(.35,light)+")";
                ctx.shadowBlur=8;
                ctx.shadowColor="#ffd86b";
                ctx.fillRect(w*.62,shoulderY+25*s,3*s,8*s);
                ctx.shadowBlur=0;
            }

            // Light only touches the side facing the active fireworks.
            if(light>.08){
                const grad=ctx.createLinearGradient(-w,0,w,0);
                grad.addColorStop(.45,"rgba(255,218,140,0)");
                grad.addColorStop(.78,"rgba(255,218,140,"+(light*.16)+")");
                grad.addColorStop(1,"rgba(255,239,190,"+(light*.24)+")");
                ctx.fillStyle=grad;
                ctx.beginPath();
                ctx.ellipse(w*.18,-H*.48,w*.52,H*.52,0,0,Math.PI*2);
                ctx.fill();
            }
            ctx.restore();
        }

        function drawRocket(f){
            ctx.save();
            ctx.fillStyle=f.color;
            ctx.shadowBlur=12;
            ctx.shadowColor=f.color;
            ctx.beginPath();
            ctx.arc(f.x,f.y,2.4,0,Math.PI*2);
            ctx.fill();
            ctx.shadowBlur=0;
            const trail=f.trail;
            for(let i=trail.length-1;i>=0;i--){
                const t=trail[i];
                const a=t.a;
                ctx.fillStyle="rgba(255,238,178,"+a+")";
                ctx.beginPath();
                ctx.arc(t.x,t.y,rand(.65,1.5),0,Math.PI*2);
                ctx.fill();
            }
            ctx.restore();
        }

        function updateFirework(f,dt){
            f.age+=dt;
            if(f.phase==="launch"){
                const q=Math.min(1,f.age/f.launchDuration);
                const eased=1-Math.pow(1-q,2.2);
                f.x=f.startX+(f.targetX-f.startX)*eased;
                f.y=f.startY+(f.targetY-f.startY)*eased;
                const prev=f.trail[0];
                f.trail.unshift({x:f.x+rand(-.7,.7),y:f.y+rand(1,3),a:rand(.42,.95)});
                if(f.trail.length>34) f.trail.pop();
                for(let i=0;i<f.trail.length;i++) f.trail[i].a*=.965;
                if(q>=1){
                    f.phase="retract";
                    f.age=0;
                }
            }else if(f.phase==="retract"){
                f.x=f.targetX; f.y=f.targetY;
                const q=Math.min(1,f.age/f.retractDuration);
                // The visible trail is erased from the ground upward.
                const keep=Math.floor(f.trail.length*(1-q));
                f.trail.length=Math.max(0,keep);
                if(q>=1){ f.phase="flash"; f.age=0; }
            }else if(f.phase==="flash"){
                f.flash=Math.max(0,1-f.age/110);
                if(f.age>=f.shellDelay){ f.phase="explode"; f.age=0; }
            }else if(f.phase==="explode"){
                f.flash=Math.max(0,1-f.age/130);
                for(const s of f.sparks){
                    if(f.age*0.001<s.delay) continue;
                    const t=Math.max(0,f.age*.001-s.delay);
                    s.x=f.vx? s.vx*t : s.vx*t;
                    s.y=s.vy*t+.5*s.gravity*t*t;
                    s.alpha=Math.max(0,1-t/s.life);
                    s.x*=Math.pow(s.drag,t*60);
                    s.y*=Math.pow(s.drag,t*60);
                }
                if(f.age>Math.max(...f.sparks.map(s=>s.life))*1000+120) f.phase="done";
            }
        }

        function drawFirework(f){
            if(f.phase==="launch"||f.phase==="retract"){
                drawRocket(f);
                return;
            }
            if(f.phase==="flash"){
                ctx.save();
                const g=ctx.createRadialGradient(f.x,f.y,0,f.x,f.y,80);
                g.addColorStop(0,"rgba(255,255,255,"+f.flash+")");
                g.addColorStop(.12,"rgba(255,220,130,"+(f.flash*.65)+")");
                g.addColorStop(1,"rgba(255,190,70,0)");
                ctx.fillStyle=g;
                ctx.beginPath();ctx.arc(f.x,f.y,80,0,Math.PI*2);ctx.fill();
                ctx.restore();
                return;
            }
            if(f.phase!=="explode") return;
            ctx.save();
            for(const s of f.sparks){
                if(!s.alpha) continue;
                const x=f.x+s.x,y=f.y+s.y;
                const blink=.72+.28*Math.sin(f.age*.018+s.twinkle);
                ctx.globalAlpha=s.alpha*blink;
                ctx.fillStyle=s.color;
                ctx.shadowBlur=5;
                ctx.shadowColor=s.color;
                ctx.beginPath();
                ctx.arc(x,y,s.size,0,Math.PI*2);
                ctx.fill();
            }
            ctx.restore();
            if(f.flash>0){
                ctx.save();
                ctx.globalAlpha=f.flash*.32;
                ctx.fillStyle="#fff7d6";
                ctx.beginPath();ctx.arc(f.x,f.y,20+f.flash*30,0,Math.PI*2);ctx.fill();
                ctx.restore();
            }
        }

        function frame(now){
            if(!document.body.classList.contains("theme-newyear") || !document.body.contains(canvas)){
                cancelAnimationFrame(raf); return;
            }
            const dt=Math.min(34,now-last); last=now;
            const w=canvas.clientWidth,h=canvas.clientHeight;
            ctx.clearRect(0,0,w,h);

            if(now>=nextLaunch){
                makeFirework();
                if(Math.random()<.28) setTimeout(()=>{if(document.body.classList.contains("theme-newyear")) makeFirework()},rand(90,240));
                nextLaunch=now+rand(850,1650);
            }

            let lightX=0,lightY=0,maxLight=0;
            for(let i=fireworks.length-1;i>=0;i--){
                const f=fireworks[i];
                updateFirework(f,dt);
                drawFirework(f);
                if(f.phase==="flash"||f.phase==="explode"){
                    const l=f.flash>0?f.flash:Math.max(0,1-f.age/900);
                    if(l>maxLight){maxLight=l;lightX=f.x;lightY=f.y;}
                }
                if(f.phase==="done") fireworks.splice(i,1);
            }

            const lightStrength=maxLight;
            for(const p of people){
                const dx=(p.x-lightX);
                const dy=(h-20)-lightY;
                const distance=Math.sqrt(dx*dx+dy*dy);
                const local=lightStrength*Math.max(0,1-distance/(w*.72));
                drawPerson(p,local);
            }
            raf=requestAnimationFrame(frame);
        }

        makePeople();
        nextLaunch=performance.now()+rand(350,800);
        raf=requestAnimationFrame(frame);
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