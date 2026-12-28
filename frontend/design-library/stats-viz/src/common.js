const $=(s,r=document)=>r.querySelector(s),$$=(s,r=document)=>[...r.querySelectorAll(s)];
const fmt=n=>n.toLocaleString('en-US');
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const tip=document.createElement('div');tip.className='tip';document.body.appendChild(tip);
document.addEventListener('pointermove',e=>{const t=e.target.closest('[data-tip]');if(!t){tip.style.opacity=0;return}tip.innerHTML=t.dataset.tip;tip.style.opacity=1;const r=tip.getBoundingClientRect();let x=e.clientX+14,y=e.clientY+14;if(x+r.width>innerWidth-8)x=e.clientX-r.width-14;if(y+r.height>innerHeight-8)y=e.clientY-r.height-14;tip.style.left=x+'px';tip.style.top=y+'px'});
const DOW=['Sun','Mon','Tue','Wed','Thu','Fri','Sat'];
const md=d=>d.toLocaleDateString('en-US',{month:'short',day:'numeric'});
/* sequential lamp ramp: ground -> brass glow */
const lamp=t=>{const a=[27,45,39],b=[240,199,102];if(t<=0)return'#17282300';const k=.12+.88*t;return`rgb(${a.map((v,i)=>Math.round(v+(b[i]-v)*k)).join(',')})`};
const fig=(el,draw)=>{const ro=new ResizeObserver(()=>{if(el.clientWidth&&el.clientHeight)draw(el.clientWidth,el.clientHeight)});ro.observe(el);return ro};
function tabs(){const go=()=>{const h=(location.hash||'#activity').slice(1);$$('[data-tab]').forEach(b=>b.setAttribute('aria-selected',b.dataset.tab===h));$$('section.tab').forEach(s=>s.hidden=s.id!==h);window.dispatchEvent(new Event('resize'))};addEventListener('hashchange',go);go()}
/* donut path */
function arcs(items,R,r,gap=.02){const tot=items.reduce((s,x)=>s+x[1],0);let a=-Math.PI/2;return items.map(it=>{const sw=it[1]/tot*Math.PI*2,a0=a+gap/2,a1=a+sw-gap/2;a+=sw;const p=(ang,rad)=>[Math.cos(ang)*rad,Math.sin(ang)*rad];const L=sw>Math.PI?1:0;const[x0,y0]=p(a0,R),[x1,y1]=p(a1,R),[x2,y2]=p(a1,r),[x3,y3]=p(a0,r);return{it,pct:it[1]/tot,d:`M${x0},${y0}A${R},${R} 0 ${L} 1 ${x1},${y1}L${x2},${y2}A${r},${r} 0 ${L} 0 ${x3},${y3}Z`}})}
