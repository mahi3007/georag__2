"use strict";

const LABELS = ["Built-up", "Vegetation", "Water", "Open Land"];
const COLORS = [[204, 104, 53], [54, 126, 84], [55, 112, 174], [204, 181, 121]];
const engine=typeof module!=="undefined" ? require("./retrieval.js") : window.GEORAG_RETRIEVAL;

function decode(data, width) {
  const raw = typeof atob === "function" ? atob(data) : Buffer.from(data, "base64").toString("latin1");
  const bytes = Uint8Array.from(raw, char => char.charCodeAt(0));
  if (width === 1) return bytes;
  const view = new DataView(bytes.buffer);
  return Uint16Array.from({length:bytes.length / 2}, (_, i) => view.getUint16(2 * i, true));
}

function load(payload) {
  function group(entries, width) {
    return Object.fromEntries(Object.entries(entries).map(([key, value]) => [key, decode(value, width)]));
  }
  return {...payload, layers:group(payload.layers, 1), ndvi:group(payload.ndvi, 2), ndbi:group(payload.ndbi, 2), ndwi:group(payload.ndwi, 2), alternative:group(payload.alternative, 1), factors:group(payload.factors, 2)};
}

function summarize(d, box, year) {
  const {left, top, right, bottom} = box;
  const total = (right-left) * (bottom-top);
  let valid = 0, common = 0, oldBuilt = 0, newBuilt = 0;
  let slopeTotal=0,slopeCount=0,agreement=0,agreementCount=0,gained=0,lost=0;
  const indicatorKeys=["ndvi","ndbi","ndwi"];
  const sums=[0,0,0], indexCounts=[0,0,0];
  let water = Infinity, road = Infinity, waterCount = 0, roadCount = 0;
  const counts = [0,0,0,0];
  for (let r = top; r < bottom; r++) for (let c = left; c < right; c++) {
    const i = r*d.width+c;
    const v = d.layers[year][i];
    const a = d.layers[2015][i], b = d.layers[2025][i];
    if (a >= 1 && a <= 4 && b >= 1 && b <= 4) {
      common++; oldBuilt += Number(a===1); newBuilt += Number(b===1);
      gained+=Number(a!==1&&b===1); lost+=Number(a===1&&b!==1);
    }
    if (v < 1 || v > 4) continue;
    valid++; counts[v-1]++;
    for(let j=0;j<3;j++){
      const index=d[indicatorKeys[j]][year][i];
      if(index!==65535){sums[j]+=index/1000-1;indexCounts[j]++;}
    }
    const alternate=d.alternative[year][i];
    if(alternate>=1&&alternate<=4){agreementCount++;agreement+=Number(alternate===v);}
    const sl = d.factors.slope[i], wa = d.factors.distance_water[i], ro = d.factors.distance_roads[i];
    if (sl !== 65535) { slopeTotal += sl/10; slopeCount++; }
    if (wa !== 65535) { water = Math.min(water, wa); waterCount++; }
    if (ro !== 65535) { road = Math.min(road, ro); roadCount++; }
  }
  let ringCount=0,ringBuilt=0;
  const radius=8;
  for(let r=Math.max(0,top-radius);r<Math.min(d.height,bottom+radius);r++){
    for(let c=Math.max(0,left-radius);c<Math.min(d.width,right+radius);c++){
      if(r>=top&&r<bottom&&c>=left&&c<right) continue;
      const v=d.layers[year][r*d.width+c];
      if(v>=1&&v<=4){ringCount++;ringBuilt+=Number(v===1);}
    }
  }
  const means=Object.fromEntries(indicatorKeys.map((key,j)=>[key,indexCounts[j]?sums[j]/indexCounts[j]:null]));
  return {total,valid,counts,common,oldBuilt,newBuilt,gained,lost,agreement,agreementCount,ringBuilt,ringCount,
    waterCount,roadCount,slopeCount,...means,slope:slopeCount?slopeTotal/slopeCount:null,
    water:waterCount?water:null,road:roadCount?road:null};
}

function attach(window, document) {
  const d = load(window.GEORAG_DATA);
  const canvas = document.getElementById("map");
  const context = canvas.getContext("2d");
  canvas.width=d.width; canvas.height=d.height;
  const year = document.getElementById("year"), layer = document.getElementById("layer");
  const purpose = document.getElementById("purpose");
  const question=document.getElementById("question");
  let anchor = null, box = null, cachedImage = null, cachedLayer = null;
  const pct = v => (100*v).toFixed(1)+"%";
  const value = (v, unit, digits=1) => v === null ? "Unavailable" : v.toFixed(digits)+unit;

  function paint() {
    const mode = layer.value, data = d.layers[year.value];
    const keyForCache = mode + ":" + year.value;
    if (cachedLayer !== keyForCache) {
      const image = context.createImageData(d.width,d.height);
      for (let i=0;i<data.length;i++) {
        let color = [218,225,218];
        if (mode==="lulc" && data[i] >= 1 && data[i] <= 4) color = COLORS[data[i]-1];
        if (mode==="urban" && data[i]===1) color = COLORS[0];
        if (["ndvi","ndbi","ndwi"].includes(mode) && d[mode][year.value][i]!==65535) {
          const t=d[mode][year.value][i]/2000;
          color=[210-170*t,190-66*t,145-92*t];
        }
        if (d.factors[mode] && d.factors[mode][i]!==65535) {
          const t=Math.min(1,d.factors[mode][i]/(mode==="slope"?300:1500));
          color=[55+170*t,115+95*t,131+48*t];
        }
        const offset = i * 4;
        image.data[offset] = color[0];
        image.data[offset+1] = color[1];
        image.data[offset+2] = color[2];
        image.data[offset+3] = 255;
      }
      cachedImage = image;
      cachedLayer = keyForCache;
    }
    context.putImageData(cachedImage,0,0);
    if (box) {
      context.fillStyle="rgba(255,255,255,.22)";
      context.fillRect(box.left,box.top,box.right-box.left,box.bottom-box.top);
      context.lineWidth=2;
      context.strokeStyle="#11271c";
      context.strokeRect(box.left,box.top,box.right-box.left,box.bottom-box.top);
    }
    const key = mode==="lulc" ? LABELS : mode==="urban" ? [LABELS[0]] : [];
    document.getElementById("legend").innerHTML = key.length
      ? key.map((name,i)=>`<span><i class="swatch" style="background:rgb(${COLORS[i].join(",")})"></i>${name}</span>`).join("")
      : (["ndvi","ndbi","ndwi"].includes(mode) ? "Tan to dark green · lower to higher index" : "Dark to light · lower to higher values");
    document.getElementById("legend").insertAdjacentHTML("beforeend", "<span>· Gray: outside layer coverage or hidden class</span>");
  }

  function render() {
    paint();
    const e=summarize(d,box,year.value), status=engine.ground(e,purpose.value,question.value);
    const [west,south,east,north]=d.extent;
    const lng=x=>(west+x/d.width*(east-west)).toFixed(5);
    const lat=y=>(north-y/d.height*(north-south)).toFixed(5);
    document.getElementById("bounds").textContent=`AOI bounds: ${lng(box.left)}, ${lat(box.bottom)} to ${lng(box.right)}, ${lat(box.top)} (longitude, latitude)`;
    const metrics=[
      ["Model coverage "+year.value,pct(e.valid/e.total)],
      ["Mean NDVI "+year.value,value(e.ndvi,"",2)],
      ["Mean NDBI "+year.value,value(e.ndbi,"",2)],
      ["Mean NDWI "+year.value,value(e.ndwi,"",2)],
      ["Mean terrain slope",value(e.slope,"°")],
      ["Surrounding built-up share",e.ringCount?pct(e.ringBuilt/e.ringCount):"Unavailable"],
      ["Model agreement in selection",e.agreementCount?pct(e.agreement/e.agreementCount):"Unavailable"],
      ["Nearest mapped water · 2015 estimate",value(e.water," m",0)],
      ["Nearest mapped road · 2026 snapshot",value(e.road," m",0)],
      ["Built-up share · 2015 → 2025",e.common ? pct(e.oldBuilt/e.common)+" → "+pct(e.newBuilt/e.common) : "Unavailable"]
    ];
    const classes=e.valid ? `<h3>Land cover · ${year.value}</h3><table><tbody>${LABELS.map((name,i)=>`<tr><th>${name}</th><td>${pct(e.counts[i]/e.valid)}</td></tr>`).join("")}</tbody></table>` : "";
    const sources=status.sources.length ? `<h3>Retrieved references</h3>${status.sources.map(s=>`<div class="source"><a href="${s.url}" target="_blank" rel="noopener">${s.title}</a><p class="muted">${s.section} · ${s.id}</p></div>`).join("")}` : "";
    const claims=status.claims.length ? `<h3>Evidence-grounded screening</h3><ul>${status.claims.map(c=>`<li>${c.text} <span class="muted">[${c.id}]</span></li>`).join("")}</ul>` : "";
    document.getElementById("report").innerHTML =
      `<div class="status"><strong>${status.title}</strong><div>${status.status}</div></div>
       <div class="cards">${metrics.map(([k,v])=>`<div class="card"><strong>${v}</strong>${k}</div>`).join("")}</div>
       <p class="muted">Shares use model-valid pixels. The change estimate uses ${e.common.toLocaleString()} pixels valid in both dates (${e.gained.toLocaleString()} gained built-up, ${e.lost.toLocaleString()} lost built-up). Surrounding share uses an eight-pixel ring. Model agreement uses ${e.agreementCount.toLocaleString()} co-covered pixels and is an uncertainty indicator, not a calibrated site probability.</p>${classes}${claims}${sources}`;
  }

  function point(event) {
    const b=canvas.getBoundingClientRect();
    return [Math.max(0,Math.min(d.width-1,Math.floor((event.clientX-b.left)*d.width/b.width))),
      Math.max(0,Math.min(d.height-1,Math.floor((event.clientY-b.top)*d.height/b.height)))];
  }
  function update(a,b) {
    box={left:Math.min(a[0],b[0]),right:Math.max(a[0],b[0])+1,top:Math.min(a[1],b[1]),bottom:Math.max(a[1],b[1])+1};
  }
  canvas.addEventListener("pointerdown", event=>{anchor=point(event); canvas.setPointerCapture(event.pointerId); update(anchor,anchor); paint();});
  canvas.addEventListener("pointermove", event=>{if(anchor){update(anchor,point(event)); paint();}});
  canvas.addEventListener("pointerup", event=>{if(anchor){update(anchor,point(event)); anchor=null; render();}});
  canvas.addEventListener("pointercancel", ()=>{anchor=null;render();});
  canvas.addEventListener("keydown", event=>{
    const move={ArrowLeft:[-8,0],ArrowRight:[8,0],ArrowUp:[0,-8],ArrowDown:[0,8]}[event.key];
    if(!move) return;
    event.preventDefault();
    const w=box.right-box.left,h=box.bottom-box.top;
    const x=Math.min(d.width-w,Math.max(0,box.left+move[0]));
    const y=Math.min(d.height-h,Math.max(0,box.top+move[1]));
    box={left:x,top:y,right:x+w,bottom:y+h}; render();
  });
  function example(){ update([331,423],[361,451]);render(); }
  [year,layer,purpose].forEach(element=>element.addEventListener("change",render));
  document.getElementById("example").addEventListener("click",example);
  document.getElementById("ask").addEventListener("click",render);
  question.addEventListener("keydown", event=>{if(event.key==="Enter")render();});
  example();
}

if (typeof module !== "undefined") module.exports={load,summarize};
if (typeof document !== "undefined") attach(window,document);
