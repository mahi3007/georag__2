"use strict";
const AP119="https://crda.ap.gov.in/APCRDAcommuni/media/apcrdadocs/developmentpromotion/Andhra%20Pradesh%20G.O.Ms.No.119%2CDt.28-03-2017-AP%20Building%20Rules-2017.pdf";
const WET="https://moef.gov.in/uploads/2019/09/Wetlands2017.pdf";
const CORPUS=[
  {id:"AP119-1",topic:"building jurisdiction authority parcel",title:"AP Building Rules · G.O.Ms.No.119",date:"2017-03-28",section:"Chapter I, Rule 1 · PDF p. 3",url:AP119+"#page=3",text:"Rule 1 sets out territorial and activity scope, including different authorities and an exclusion for the Capital City Area within the APCRDA clause. Confirm the parcel's authority and applicable regime."},
  {id:"AP119-31",topic:"building permit application water adjacency documents",title:"AP Building Rules · G.O.Ms.No.119",date:"2017-03-28",section:"Building application documentation · PDF p. 31",url:AP119+"#page=31",text:"The documentation list refers to Revenue and Irrigation no-objection certificates for lands abutting waterbodies, watercourses or nalas, where required. Verify boundary adjacency and the current requirements."},
  {id:"AP119-106",topic:"water waterbody river buffer development wetland boundary",title:"AP Building Rules · G.O.Ms.No.119",date:"2017-03-28",section:"Water Bodies provision · PDF p. 106",url:AP119+"#page=106",text:"The waterbody provision addresses beds, full tank levels and water-related buffers. Its boundary and classification inputs must be verified against competent authority records before assessing a parcel."},
  {id:"AP4-2025",topic:"amendment current rules date building permit",title:"AP Building Rules amendment · G.O.Ms.No.4",date:"2025-01-09",section:"Final notification and references · PDF p. 1",url:"https://crda.ap.gov.in/APCRDADOCS/GOSACTSRULES/Rules/01~15422025MAUD_35090_MS4.pdf#page=1",text:"This order amends the AP Building Rules and cites a sequence of earlier orders. Check the provision version and any subsequent changes for the assessment date."},
  {id:"AP94-2018",topic:"layout subdivision land development authority jurisdiction",title:"Land Development Rules applicability · G.O.Ms.No.94",date:"2018-03-08",section:"Order · PDF p. 1",url:"https://crda.ap.gov.in/APCRDADOCS/GOSACTSRULES/Rules/01~16372018MAUD_MS94.PDF#page=1",text:"The order addresses applicability of the AP Layout and Sub-division Rules to the APCRDA area. Check the exact jurisdiction and underlying rules before completing a layout screen."},
  {id:"APCRDA-ZDP",topic:"Vijayawada zoning proposed land use plan planning parcel",title:"APCRDA Zonal Development Plans",date:null,section:"Vijayawada proposed land-use map · entry 9",url:"https://crda.ap.gov.in/apcrdav2/views/ZDP.aspx",text:"The planning index lists a proposed Vijayawada land-use map. Obtain the applicable notified plan and its adoption status before assigning an official parcel zone."},
  {id:"WET-3",topic:"wetland wetland notification jurisdiction environmental",title:"Wetlands (Conservation and Management) Rules, 2017",date:"2017-09-26",section:"Rule 3 · PDF p. 9",url:WET+"#page=9",text:"Rule 3 defines the categories to which the rules apply. A satellite water or wetland observation alone does not establish that a site falls in one of those categories."},
  {id:"WET-4",topic:"wetland wetland conservation construction environmental restrictions",title:"Wetlands (Conservation and Management) Rules, 2017",date:"2017-09-26",section:"Rule 4 · PDF p. 9",url:WET+"#page=9",text:"Rule 4 provides activity restrictions for wetlands within scope. Verify the notification and mapped legal boundary, and review the site-specific conditions before drawing conclusions."}
];
const tokens = s => s.toLowerCase().match(/[a-z0-9]+/g) || [];
const index = CORPUS.map(p=>tokens(p.topic+" "+p.text));
const meanLength=index.reduce((n,t)=>n+t.length,0)/index.length;

function retrieve(query, limit=4) {
  const terms=[...new Set(tokens(query))];
  return CORPUS.map((passage,i)=>{
    const words=index[i];
    let score=0;
    for(const term of terms){
      const count=words.filter(w=>w===term).length;
      if(!count) continue;
      const freq=index.filter(w=>w.includes(term)).length;
      const idf=Math.log(1+(index.length-freq+.5)/(freq+.5));
      score+=idf*(count*2.2)/(count+1.2*(.25+.75*words.length/meanLength));
    }
    return {...passage,score};
  }).filter(p=>p.score>0).sort((a,b)=>b.score-a.score||a.id.localeCompare(b.id)).slice(0,limit);
}

function ground(e,purpose,question) {
  if(!e.valid) return {title:"Insufficient map coverage",claims:[],sources:[],status:"No site assessment generated"};
  const water=e.counts[2]>0||(e.water!==null&&e.water<=100);
  const purposeTerms={building:"building permit jurisdiction amendment",subdivision:"layout subdivision jurisdiction authority",exploration:"Vijayawada zoning proposed land use plan"};
  const query=[purposeTerms[purpose],water?"water waterbody river buffer boundary wetland":"zoning planning parcel",
    e.common&&e.newBuilt>e.oldBuilt?"development land use change":"",question].join(" ");
  const retrieved=retrieve(query);
  const permittedByContext=retrieved.filter(p=>water||!["AP119-31","AP119-106","WET-3","WET-4"].includes(p.id)||
    /water|wetland|river|buffer/i.test(question));
  const claims=permittedByContext.map(p=>({id:p.id,text:p.text}));
  return {title:water?"Water-related review indicated":"Planning review required",claims,sources:permittedByContext,
    status:"Applicability unresolved. Verify the competent authority, parcel zoning, current provisions and certified boundaries."};
}

const engine={retrieve,ground};
if(typeof module!=="undefined")module.exports=engine;
if(typeof window!=="undefined")window.GEORAG_RETRIEVAL=engine;
