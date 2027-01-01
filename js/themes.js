(function(){
"use strict";

const API="/api/site-theme";
let currentTheme="default";

function createScene(){
    const layer=document.getElementById("misuki-theme-layer");
    if(!layer) return;
    const staleTrailOverlay=document.getElementById("misuki-newyear-trail-overlay");
    if(staleTrailOverlay) staleTrailOverlay.remove();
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
        const oldTrailOverlay=document.getElementById("misuki-newyear-trail-overlay");
        if(oldTrailOverlay) oldTrailOverlay.remove();

        layer.innerHTML=
            '<div class="misuki-newyear-sky" aria-hidden="true"></div>'+
            '<canvas class="misuki-newyear-canvas" aria-hidden="true"></canvas>';

        const canvas=layer.querySelector(".misuki-newyear-canvas");
        const ctx=canvas.getContext("2d");

        const trailOverlay=document.createElement("canvas");
        trailOverlay.id="misuki-newyear-trail-overlay";
        trailOverlay.setAttribute("aria-hidden","true");
        document.body.appendChild(trailOverlay);
        const trailCtx=trailOverlay.getContext("2d");
        const mobile=window.innerWidth<700;
        const palette=["#ffd45e","#8eb2ff","#ff718e","#fff1b0","#7ee8fa","#f6f7ff","#ff9f4a","#b99cff"];
        const people=[];
        const fireworks=[];
        let raf=0;
        let last=performance.now();
        let nextLaunch=0;

        const resize=()=>{
            const dpr=Math.min(window.devicePixelRatio||1,1.5);
            const w=Math.max(1,layer.clientWidth);
            const h=Math.max(1,layer.clientHeight);
            canvas.width=Math.round(w*dpr);
            canvas.height=Math.round(h*dpr);
            canvas.style.width=w+"px";
            canvas.style.height=h+"px";
            trailOverlay.width=Math.round(w*dpr);
            trailOverlay.height=Math.round(h*dpr);
            trailOverlay.style.width=w+"px";
            trailOverlay.style.height=h+"px";
            trailOverlay.style.position="fixed";
            trailOverlay.style.zIndex="95";
            trailOverlay.style.pointerEvents="none";
            trailOverlay.style.opacity="1";
            trailOverlay.style.visibility="visible";
            trailCtx.setTransform(dpr,0,0,dpr,0,0);
        };
        resize();

        // The theme layer changes height whenever the footer enters/leaves
        // the viewport. Keep the canvas backing buffer synchronized with that
        // height so the scene cannot continue using an old viewport size.
        if(window.ResizeObserver){
            if(layer.__misukiNewYearResizeObserver) layer.__misukiNewYearResizeObserver.disconnect();
            layer.__misukiNewYearResizeObserver=new ResizeObserver(()=>resize());
            layer.__misukiNewYearResizeObserver.observe(layer);
        }

        const rand=(a,b)=>a+Math.random()*(b-a);
        const choose=a=>a[Math.floor(Math.random()*a.length)];

        function makePeople(){
            const count=mobile?8:14;
            for(let i=0;i<count;i++){
                people.push({
                    x:rand(-10,canvas.clientWidth+10),
                    scale:rand(mobile?.56:.66,mobile?.78:.96),
                    lean:rand(-.035,.035),
                    height:rand(.94,1.08),
                    shoulder:rand(.92,1.08),
                    pose:Math.random(),
                    armPose:Math.random(),
                    phone:Math.random()<.20
                });
            }
            people.sort((a,b)=>a.scale-b.scale);
        }

        function makeFirework(initialAge=0){
            const w=canvas.clientWidth,h=canvas.clientHeight;
            const targetY=rand(h*.14,h*.44);
            const startX=rand(w*.08,w*.92);
            const targetX=startX+rand(-w*.12,w*.12);
            const apexTime=rand(900,1350);
            const distance=h+18-targetY;
            const gravity=(2*distance)/(apexTime*apexTime);
            const vy0=-gravity*apexTime;
            const vx0=(targetX-startX)/apexTime;
            const retractDuration=rand(110,180);
            const color=choose(palette);
            const count=Math.floor(mobile?rand(52,78):rand(78,116));
            const sparks=[];
            const shellType=Math.random();
            for(let i=0;i<count;i++){
                const angle=Math.random()*Math.PI*2;
                let speed=rand(mobile?125:165,mobile?235:320);
                if(shellType<.18) speed*=rand(.72,1.02);
                sparks.push({
                    vx:Math.cos(angle)*speed,
                    vy:Math.sin(angle)*speed,
                    gravity:rand(85,145),
                    size:rand(.7,2.1),
                    color:Math.random()<.76?color:choose(palette),
                    life:rand(1.9,2.7),
                    delay:rand(0,.075),
                    twinkle:rand(0,8),
                    drag:rand(.985,.998)
                });
            }
            fireworks.push({
                x:startX,y:h+18,startX,targetX,targetY,
                vx0,vy0,gravity,apexTime,retractDuration,
                age:initialAge,phase:"launch",color,trail:[],sparks,flash:0,shellType
            });
        }

        function drawPerson(p,light){
            const wCanvas=canvas.clientWidth, hCanvas=canvas.clientHeight;
            const railY=hCanvas*.78;
            // Feet sit on the promenade just before the railing. The railing
            // is behind the people and the sea starts beyond it.
            const groundY=railY-8;
            const base=Math.min(hCanvas-8,groundY);
            const x=Math.max(-20,Math.min(wCanvas+20,p.x));
            const s=p.scale, H=118*p.height*s, w=31*p.shoulder*s;
            ctx.save();
            ctx.translate(x,base);
            ctx.rotate(p.lean);

            // A real silhouette stays dark. Firework light only catches its edge.
            ctx.fillStyle="#030406";
            ctx.strokeStyle="#030406";
            ctx.shadowBlur=0;

            const headY=-H+11*s;
            ctx.beginPath();
            ctx.arc(0,headY,7.2*s,0,Math.PI*2);
            ctx.fill();

            const shoulderY=-H+25*s;
            const hipY=-H+78*s;

            ctx.beginPath();
            ctx.moveTo(-w*.34,shoulderY);
            ctx.quadraticCurveTo(-w*.48,-H+46*s,-w*.25,hipY);
            ctx.quadraticCurveTo(0,hipY+4*s,w*.25,hipY);
            ctx.quadraticCurveTo(w*.48,-H+46*s,w*.34,shoulderY);
            ctx.quadraticCurveTo(0,-H+20*s,-w*.34,shoulderY);
            ctx.fill();

            // Short, proportional arms.
            ctx.lineCap="round";
            ctx.lineWidth=Math.max(3.2,4.2*s);
            const leftLift=p.armPose<.34?-14:(p.armPose<.67?5:18);
            const rightLift=p.pose<.3?20:(p.pose<.62?-4:-16);
            ctx.beginPath();
            ctx.moveTo(-w*.30,shoulderY+4*s);
            ctx.quadraticCurveTo(-w*.52,shoulderY+18*s,-w*.42+leftLift*s,shoulderY+34*s);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(w*.30,shoulderY+4*s);
            ctx.quadraticCurveTo(w*.52,shoulderY+18*s,w*.42+rightLift*s,shoulderY+34*s);
            ctx.stroke();

            // Legs are short enough to read as legs, not long sticks.
            ctx.lineWidth=Math.max(4,5*s);
            ctx.beginPath();
            ctx.moveTo(-w*.13,hipY);
            ctx.quadraticCurveTo(-w*.16,-H+55*s,-w*.15,-4*s);
            ctx.stroke();
            ctx.beginPath();
            ctx.moveTo(w*.13,hipY);
            ctx.quadraticCurveTo(w*.16,-H+55*s,w*.15,-4*s);
            ctx.stroke();

            if(p.phone){
                ctx.fillStyle=light>.08?"rgba(255,235,170,.95)":"#11151a";
                ctx.fillRect(w*.35,shoulderY+21*s,2.5*s,5*s);
            }

            // Firework light is a subtle edge highlight, never a white head/body.
            if(light>.025){
                ctx.save();
                const edge=ctx.createLinearGradient(-w,0,w,0);
                edge.addColorStop(.52,"rgba(255,210,120,0)");
                edge.addColorStop(.82,"rgba(255,210,120,"+(light*.16)+")");
                edge.addColorStop(1,"rgba(255,239,190,"+(light*.24)+")");
                ctx.fillStyle=edge;
                ctx.beginPath();
                ctx.ellipse(w*.20,-H*.48,w*.42,H*.46,0,0,Math.PI*2);
                ctx.fill();
                ctx.restore();
            }
            ctx.restore();
        }

        function drawRocket(f,trailProgress=0,drawHead=true,targetCtx=ctx){
            // Launch trail renderer. The existing rocket/explosion physics stays
            // untouched; trailProgress is only a visual fade after the apex.
            const trail=f.trail;
            const progress=Math.max(0,Math.min(1,trailProgress));
            if(trail.length>=2){
                targetCtx.save();
                targetCtx.globalCompositeOperation="source-over";
                targetCtx.lineCap="round";
                targetCtx.lineJoin="round";

                // Oldest points are at the end of the array. Increasing
                // progress therefore removes the trail from the bottom upward,
                // while the newest points remain attached to the burst point.
                for(let j=trail.length-1;j>0;j--){
                    const oldness=j/(trail.length-1);
                    const remaining=1-progress;
                    if(oldness>remaining) continue;
                    const fade=Math.max(.16,Math.min(1,(trail.length-j)/18));
                    const fadeByAge=progress>0
                        ?Math.max(.05,1-(oldness/Math.max(.001,remaining))*.72)
                        :1;
                    const visibleFade=fade*fadeByAge;
                    const p0=trail[j];
                    const p1=trail[j-1];

                    targetCtx.globalAlpha=.92*visibleFade;
                    targetCtx.strokeStyle="rgba(255,176,48,1)";
                    targetCtx.lineWidth=7.5*fade+1.5;
                    targetCtx.beginPath();
                    targetCtx.moveTo(p0.x,p0.y);
                    targetCtx.lineTo(p1.x,p1.y);
                    targetCtx.stroke();

                    targetCtx.globalAlpha=.98*visibleFade;
                    targetCtx.strokeStyle="rgba(255,241,177,1)";
                    targetCtx.lineWidth=3.1*fade+1;
                    targetCtx.beginPath();
                    targetCtx.moveTo(p0.x,p0.y);
                    targetCtx.lineTo(p1.x,p1.y);
                    targetCtx.stroke();
                }

                // Bright hot plume immediately behind the rocket.
                const hotCount=Math.min(11,trail.length-1);
                for(let j=hotCount;j>0;j--){
                    const oldness=j/Math.max(1,hotCount-1);
                    if(progress>0 && oldness>1-progress) continue;
                    const p0=trail[j];
                    const p1=trail[j-1];
                    const fade=1-j/(hotCount+1);
                    targetCtx.globalAlpha=(.65+.35*fade)*(progress>0?Math.max(.08,1-progress):1);
                    targetCtx.strokeStyle="rgba(255,255,248,1)";
                    targetCtx.lineWidth=4.5-2*fade;
                    targetCtx.beginPath();
                    targetCtx.moveTo(p0.x,p0.y);
                    targetCtx.lineTo(p1.x,p1.y);
                    targetCtx.stroke();
                }

                // A few tiny embers make the plume readable even on small screens.
                targetCtx.fillStyle="rgba(255,235,165,1)";
                for(let j=0;j<Math.min(8,trail.length);j+=2){
                    const oldness=j/Math.max(1,Math.min(8,trail.length)-1);
                    if(progress>0 && oldness>1-progress) continue;
                    const p=trail[j];
                    targetCtx.globalAlpha=(.45+.45*(1-j/Math.max(1,Math.min(8,trail.length)-1)))
                        *(progress>0?Math.max(.08,1-progress):1);
                    targetCtx.beginPath();
                    targetCtx.arc(p.x,p.y,.9+j*.05,0,Math.PI*2);
                    targetCtx.fill();
                }
                targetCtx.restore();
            }else if(trail.length===1 && progress<1){
                const t=trail[0];
                targetCtx.save();
                targetCtx.fillStyle="#fff4be";
                targetCtx.globalAlpha=Math.max(.08,1-progress);
                targetCtx.beginPath();
                targetCtx.arc(t.x,t.y,2.4,0,Math.PI*2);
                targetCtx.fill();
                targetCtx.restore();
            }

            // Do not redraw the rocket head after the apex; the explosion core
            // takes over at that point.
            if(drawHead && progress===0){
                targetCtx.save();
                targetCtx.fillStyle=f.color;
                targetCtx.globalAlpha=1;
                targetCtx.beginPath();
                targetCtx.arc(f.x,f.y,2.8,0,Math.PI*2);
                targetCtx.fill();
                targetCtx.restore();
            }
        }
        function updateFirework(f,dt){
            f.age+=dt;
            if(f.phase==="launch"||f.phase==="retract"){
                const t=f.age*.001;
                f.x=f.startX+f.vx0*t;
                f.y=f.startY+f.vy0*t+.5*f.gravity*t*t;

                f.trail.unshift({x:f.x,y:f.y+1.5,a:1,t:f.age});
                if(f.trail.length>120) f.trail.pop();
                // Keep the history tied to real elapsed time as well as a
                // point-count cap, so frame rate cannot silently change the
                // visible trail length.
                while(f.trail.length>2 && f.age-f.trail[f.trail.length-1].t>1500) f.trail.pop();

                // The rocket keeps following the ballistic trajectory right up
                // to the apex. During the final interval only the oldest trail
                // points are removed, making the trail retract from bottom to top.
                const remaining=f.apexTime-f.age;
                if(remaining<=f.retractDuration){
                    f.phase="retract";
                    const q=Math.max(0,Math.min(1,1-remaining/f.retractDuration));
                    const keep=Math.max(2,Math.floor(120*(1-q)));
                    if(f.trail.length>keep) f.trail.length=keep;
                }
                if(f.age>=f.apexTime){
                    // Keep the last launch points through this frame so the
                    // trail reaches the explosion instead of disappearing first.
                    if(f.trail.length>36) f.trail.length=36;
                    f.x=f.targetX;
                    f.y=f.targetY;
                    f.phase="flash";
                    f.age=0;
                }
            }else if(f.phase==="flash"){
                f.flash=Math.max(0,1-f.age/220);
                if(f.age>=90){ f.phase="explode"; f.age=0; }
            }else if(f.phase==="explode"){
                f.flash=Math.max(0,1-f.age/135);
                for(const s of f.sparks){
                    if(f.age*.001<s.delay) continue;
                    const t=Math.max(0,f.age*.001-s.delay);
                    const drag=Math.pow(s.drag,t*60);
                    s.x=s.vx*t*drag;
                    s.y=(s.vy*t+.5*s.gravity*t*t)*drag;
                    s.alpha=Math.max(0,1-t/s.life);
                }
                if(f.age>Math.max(...f.sparks.map(s=>s.life))*1000+120) f.phase="done";
            }
        }

        function drawFirework(f){
            if(f.phase==="launch"||f.phase==="retract") return;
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
            // Avoid an expensive blurred shadow operation for every particle on
            // every frame. The particles remain crisp; the single glow pass
            // below supplies the luminous atmosphere without causing frame stalls.
            ctx.shadowBlur=0;
            for(const s of f.sparks){
                if(!s.alpha) continue;
                const x=f.x+s.x,y=f.y+s.y;
                const blink=.72+.28*Math.sin(f.age*.018+s.twinkle);
                ctx.globalAlpha=s.alpha*blink;
                ctx.fillStyle=s.color;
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

        function drawSceneBase(){
            const w=canvas.clientWidth,h=canvas.clientHeight;
            // Depth order is visual and explicit:
            // people -> promenade/ground -> railing -> sea -> sky.
            // One fixed perspective line for the whole scene:
            // promenade -> railing -> sea. Keeping these anchors together
            // prevents the crowd from ever visually standing in the water.
            const railY=h*.87;
            const seaY=Math.min(h-1,railY+28);
            const groundTop=Math.max(0,railY-88);

            const sea=ctx.createLinearGradient(0,seaY,0,h);
            sea.addColorStop(0,"rgba(5,13,22,.95)");
            sea.addColorStop(1,"rgba(1,5,10,1)");
            ctx.fillStyle=sea;
            ctx.fillRect(0,seaY,w,h-seaY);

            // Dark promenade under the crowd. It is intentionally distinct from
            // the water so the feet have a real visual surface to stand on.
            const ground=ctx.createLinearGradient(0,groundTop,0,seaY);
            ground.addColorStop(0,"rgba(18,23,29,1)");
            ground.addColorStop(.18,"rgba(11,15,20,1)");
            ground.addColorStop(.78,"rgba(6,9,13,1)");
            ground.addColorStop(1,"rgba(3,6,10,1)");
            ctx.fillStyle=ground;
            ctx.fillRect(0,groundTop,w,seaY-groundTop);

            // A restrained promenade texture makes the footing unambiguous
            // without turning the foreground into a bright platform.
            ctx.save();
            ctx.globalAlpha=.42;
            ctx.strokeStyle="rgba(111,121,130,.22)";
            ctx.lineWidth=1;
            for(let y=groundTop+14;y<seaY;y+=18){
                ctx.beginPath();
                ctx.moveTo(0,y);
                ctx.lineTo(w,y);
                ctx.stroke();
            }
            ctx.globalAlpha=.5;
            ctx.strokeStyle="rgba(170,178,184,.18)";
            ctx.beginPath();
            ctx.moveTo(0,groundTop+1);
            ctx.lineTo(w,groundTop+1);
            ctx.stroke();
            ctx.restore();

            // Broken reflections of distant light on the water.
            ctx.globalAlpha=.16;
            for(let i=0;i<18;i++){
                const x=(i+.5)*w/18+Math.sin(i*7.1)*12;
                ctx.fillStyle="#8ca7c4";
                ctx.fillRect(x,seaY+8+(i%4)*8,rand(8,28),1);
            }
            ctx.globalAlpha=1;
        }

        function drawRail(){
            const w=canvas.clientWidth,h=canvas.clientHeight;
            const y=h*.78;
            ctx.save();
            ctx.strokeStyle="rgba(42,49,56,.98)";
            ctx.lineWidth=6;
            ctx.beginPath();ctx.moveTo(0,y);ctx.lineTo(w,y);ctx.stroke();
            ctx.lineWidth=4;
            ctx.beginPath();ctx.moveTo(0,y+20);ctx.lineTo(w,y+20);ctx.stroke();
            for(let x=10;x<w;x+=Math.max(52,w/11)){
                ctx.beginPath();ctx.moveTo(x,y-2);ctx.lineTo(x,y+34);ctx.stroke();
            }
            ctx.restore();
        }

        function syncNewYearViewportBounds(){
            const vv=window.visualViewport;
            const viewportHeight=Math.max(1,Math.round((vv ? vv.height : window.innerHeight)));
            const viewportTop=vv ? Math.max(0,vv.offsetTop||0) : 0;
            const footer=document.querySelector("footer");
            let footerTop=Infinity;
            if(footer){
                const rect=footer.getBoundingClientRect();
                if(Number.isFinite(rect.top)) footerTop=rect.top;
            }
            const visibleHeight=Math.max(0,Math.min(viewportHeight,footerTop));
            // Keep the theme's coordinate system equal to the viewport while
            // scrolling. The footer is a clipping boundary, not a new scene
            // height, so people/rail/sea never jump, squash or move relative
            // to each other when the footer enters the viewport.
            layer.style.height=visibleHeight+"px";
            layer.style.top=viewportTop+"px";
            layer.style.setProperty("--misuki-viewport-height",visibleHeight+"px");
            layer.style.setProperty("--misuki-scene-height",visibleHeight+"px");
            layer.style.setProperty("--misuki-scene-height-px",visibleHeight+"px");
            layer.style.clipPath="none";
            layer.style.webkitClipPath="none";
        }

        function frame(now){
            if(!document.body.classList.contains("theme-newyear") || !document.body.contains(canvas)){
                cancelAnimationFrame(raf); return;
            }

            const dt=Math.min(34,now-last); last=now;
            const w=canvas.clientWidth,h=canvas.clientHeight;
            ctx.clearRect(0,0,w,h);

            // Hard clip to the actual visible theme viewport. Even while the
            // page is scrolling and the footer moves into view, no firework,
            // person, water or rail can paint outside this rectangle.
            ctx.save();
            ctx.beginPath();
            ctx.rect(0,0,w,h);
            ctx.clip();

            drawSceneBase();

            if(now>=nextLaunch){
                // Keep a steady show without creating too many simultaneous
                // shells. This changes launch density only; particle physics
                // and explosion dispersion remain untouched.
                makeFirework();
                nextLaunch=now+rand(430,620);
            }

            for(let i=fireworks.length-1;i>=0;i--){
                const f=fireworks[i];
                updateFirework(f,dt);
                if(f.phase==="done") fireworks.splice(i,1);
            }

            // Exact scene depth, from the viewer into the distance:
            // YOU -> PEOPLE -> GROUND -> RAIL -> SEA -> SKY.
            // The canvas draws the distant layers first, then the railing,
            // then the people, so people remain in front of the railing.
            for(const f of fireworks){
                if(f.phase==="flash" || f.phase==="explode") drawFirework(f);
            }

            // RAIL is behind PEOPLE in the requested depth order.
            drawRail();

            for(const p of people){
                let local=0;
                for(const f of fireworks){
                    if(f.phase!=="flash" && f.phase!=="explode") continue;
                    const intensity=f.flash>0?f.flash:Math.max(0,1-f.age/850);
                    const dx=p.x-f.x;
                    const dy=(h*.78)-f.y;
                    const distance=Math.sqrt(dx*dx+dy*dy);
                    local=Math.max(local,intensity*Math.max(0,1-distance/(w*.82)));
                }
                drawPerson(p,local);
            }

            ctx.restore();

            // Foreground-only trail pass. The separate canvas is above page
            // content but remains below the opaque footer, so the rocket trail
            // cannot be hidden by cards and cannot cross the footer.
            trailCtx.clearRect(0,0,w,h);
            trailCtx.save();
            trailCtx.beginPath();
            trailCtx.rect(0,0,w,h);
            trailCtx.clip();
            for(const f of fireworks){
                if(f.phase==="launch" || f.phase==="retract"){
                    drawRocket(f,0,true,trailCtx);
                }else if(f.phase==="flash" || f.phase==="explode"){
                    const fadeWindow=450;
                    const elapsedAfterApex=f.phase==="flash" ? f.age : 90+f.age;
                    drawRocket(f,elapsedAfterApex/fadeWindow,false,trailCtx);
                }
            }
            trailCtx.restore();

            raf=requestAnimationFrame(frame);
        }

        makePeople();
        // Seed the sky at different points in the lifecycle so the first frame
        // is already a live show rather than the beginning of a finite batch.
        makeFirework(0);
        makeFirework(380);
        makeFirework(760);
        nextLaunch=performance.now()+rand(180,320);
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
            image.src="/assets/images/icon.svg?v=20";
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
    const faviconVersion="v=28-"+encodeURIComponent(currentTheme||"default");
    const faviconHref=faviconPath+"?"+faviconVersion;
    const setFavicon=(href)=>{
        const mimeType=faviconMime[currentTheme]||"image/png";
        const oldLinks=[...document.querySelectorAll('link[rel="icon"],link[rel="shortcut icon"]')];

        const icon=document.createElement("link");
        icon.rel="icon"; icon.type=mimeType; icon.href=href;
        icon.dataset.misukiThemeFavicon="1";
        document.head.appendChild(icon);

        const shortcut=document.createElement("link");
        shortcut.rel="shortcut icon"; shortcut.type=mimeType; shortcut.href=href;
        shortcut.dataset.misukiThemeFavicon="1";
        document.head.appendChild(shortcut);

        // Leave the new links in place before removing the old ones.
        oldLinks.forEach(link=>{
            if(link!==icon && link!==shortcut) link.remove();
        });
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
        const viewportHeight=Math.max(1,Math.round((vv ? vv.height : window.innerHeight)));
        const viewportTop=vv ? Math.max(0,vv.offsetTop||0) : 0;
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

        // The theme keeps a viewport-sized coordinate system, but the
        // footer is a solid, absolute visual boundary: theme pixels are
        // clipped exactly at its top edge and can never render through it.
        layer.style.height=roundedHeight+"px";
        layer.style.top=viewportTop+"px";
        layer.style.bottom="auto";
        layer.style.setProperty("--misuki-viewport-height",roundedHeight+"px");
        layer.style.setProperty("--misuki-scene-height",roundedHeight+"px");
        layer.style.setProperty("--misuki-scene-height-px",roundedHeight+"px");
        layer.style.clipPath="none";
        layer.style.webkitClipPath="none";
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
        // Do not recreate the scene every 15 seconds when the server theme
        // has not changed. Recreating the New Year canvas was the source of
        // the visible "GIF-like" restart and the 1–2 second reset pause.
        if(serverTheme!==currentTheme) applyTheme(serverTheme);
        else updateThemeViewport();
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