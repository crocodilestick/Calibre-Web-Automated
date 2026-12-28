/* Sample data shaped like /api/v1/cwa/stats, /cwa/status and /cwa/stats/{activity,library,api,history tabs}. */
const PAL={brass:'#c7922e',verd:'#14a596',madder:'#d65f55',lapis:'#6a8ae0',moss:'#78a84f',heather:'#b07cc6',copper:'#c46f35',sky:'#44a9cc'};
const SLOTS=[PAL.brass,PAL.verd,PAL.madder,PAL.lapis,PAL.moss,PAL.heather,PAL.copper,PAL.sky];
const rng=(s=>()=>{s|=0;s=s+0x6D2B79F5|0;let t=Math.imul(s^s>>>15,1|s);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296})(20261209);
const ri=(a,b)=>a+Math.floor(rng()*(b-a+1));
const END=new Date(2026,11,9);
const DAYS=[...Array(30)].map((_,i)=>{const d=new Date(END);d.setDate(d.getDate()-29+i);return d});
const iso=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
const EV=[['DOWNLOAD','Downloads',PAL.brass],['READ','Reads',PAL.verd],['EMAIL','Send to e-reader',PAL.madder],['LOGIN','Logins',PAL.lapis],['KOBO_SYNC','Kobo syncs',PAL.moss],['SEARCH','Searches',PAL.heather],['OPDS_ACCESS','OPDS',PAL.copper]];
const EVBASE={DOWNLOAD:3,READ:6,EMAIL:.7,LOGIN:4.5,KOBO_SYNC:13,SEARCH:3.8,OPDS_ACCESS:6.5};
const timeline=DAYS.map((d,i)=>{const wk=[0,6].includes(d.getDay())?1.55:1;const trend=.75+i/60;const o={day:iso(d),date:d};
  EV.forEach(([k])=>{o[k]=Math.max(0,Math.round(EVBASE[k]*wk*trend*(.45+rng()*1.1)))});
  if(i===22){o.DOWNLOAD+=9;o.EMAIL+=4}return o});
const evTotal=k=>timeline.reduce((s,d)=>s+d[k],0);
const STATS={
 totals:{conversions:65,enforcement:146,epub_fixes:1342,imports:212,total_books:281},
 status:{services:{ok:true,ingest:true,metadata_change_detector:true},ingest:{state:'idle',retry_queue_size:0,last:'Klara and the Sun.mobi, 2h ago'},convert_library:'finished',epub_fixer:'idle',duplicate_scan_running:false},
 activity:{
  users:[{id:1,name:'jack',events:528,spark:[]},{id:3,name:'mira',events:341,spark:[]},{id:4,name:'theo',events:212,spark:[]},{id:-1,name:'Kobo (no login)',events:131,spark:[]},{id:5,name:'guest',events:44,spark:[]}],
  timeline,
  top_books:[
   ['Crying in H Mart','Michelle Zauner',PAL.madder,31],['Klara and the Sun','Kazuo Ishiguro',PAL.lapis,24],['Project Hail Mary','Andy Weir',PAL.brass,22],
   ['Red Rising','Pierce Brown',PAL.copper,19],['Piranesi','Susanna Clarke',PAL.verd,17],['A Beautifully Foolish Endeavor','Hank Green',PAL.heather,14],
   ['Throne of Glass','Sarah J. Maas',PAL.sky,12],['Mythos','Stephen Fry',PAL.moss,9]].map(([title,author,color,hits])=>({title,author,color,hits})),
  hourly:[...Array(7)].map((_,dow)=>[...Array(24)].map((_,h)=>{const eve=Math.exp(-((h-21)**2)/7)*14,lunch=Math.exp(-((h-12.5)**2)/2)*5,morn=Math.exp(-((h-7.5)**2)/1.5)*(dow%6?4:1),wkd=(dow===0||dow===6)?Math.exp(-((h-15)**2)/12)*8:0;return Math.max(0,Math.round((eve+lunch+morn+wkd)*(.6+rng()*.8)-1))})),
  velocity:[['Nov 2',3],['Nov 9',5],['Nov 16',4],['Nov 23',7],['Nov 30',6],['Dec 7',4]],
  formats:[['EPUB',58,PAL.brass],['KEPUB',29,PAL.verd],['PDF',6,PAL.madder],['AZW3',3,PAL.lapis]],
  discovery:[['Search',38,PAL.heather],['Book page',27,PAL.brass],['Magic shelves',19,PAL.verd],['Hot books',9,PAL.madder],['Discover',7,PAL.lapis]],
  devices:[['Kobo',41,PAL.moss],['Phone',27,PAL.verd],['Desktop',24,PAL.brass],['Tablet',8,PAL.lapis]],
  failed_logins:[['172.28.0.3','jack','2026-12-09 17:20',2],['10.0.4.18','admin','2026-12-06 03:12',7],['172.28.0.3','mira','2026-12-02 21:45',1]],
  session:{average_minutes:23.4,median_minutes:14,distribution:[[0,41],[10,33],[20,21],[30,14],[45,9],[60,5],[90,3],[120,2]]},
  search:{total_searches:117,successful_searches:81,success_rate:69.2,trend:8.1},
  shelves:[['Yet to Read',23,4],['Currently Reading',11,6],['Highly Rated',9,0],['Hail Reaper',6,1],['Gift ideas',4,2]],
  recent_searches:[['piranesi','mira','21:04'],['ishiguro','jack','20:51'],['red rising','theo','18:12'],['dune messiah','jack','Mon'],['cookbook','mira','Sun']]
 },
 library:{
  growth:DAYS.map((d,i)=>({day:iso(d),date:d,added:[2,12,18,25].includes(i)?ri(3,6):(rng()<.25?ri(1,2):0)})),
  formats:[['EPUB',281,PAL.brass],['KEPUB',122,PAL.verd],['PDF',14,PAL.madder],['AZW3',9,PAL.lapis],['MOBI',6,PAL.moss],['CBZ',4,PAL.heather]],
  conversion:{total:65,successful:61,failed:4,success_rate:93.8,trend:12.4},
  books_added:{total:16,trend:45.5},
  rating:{average:4.0,trend:.2,distribution:[[1,2],[2,5],[3,19],[4,38],[5,24]],unrated_pct:68.6},
  series:[['Harry Potter',7,7],['Throne of Glass',8,8],['Cut & Run',9,9],['Red Rising',6,6],['The Expanse',6,9],['Dune',4,6],['Heartstopper',5,5],['Discworld',11,41],['Wayward Children',3,9],['Murderbot Diaries',5,7]],
  pub_years:(()=>{const o=[];for(let y=1937;y<=2026;y++){let c=y<1990?(rng()<.25?1:0):y<2005?ri(0,3):y<2015?ri(3,9):ri(9,24);if(y>2023)c=ri(5,12);o.push([y,c])}return o})(),
  most_fixed:[['Harry Potter and the Chamber of Secrets','J. K. Rowling',13,'Feb 1'],['Harry Potter and the Goblet of Fire','J. K. Rowling',13,'Feb 1'],['Harry Potter and the Half-Blood Prince','J. K. Rowling',13,'Feb 1'],['A Beautifully Foolish Endeavor','Hank Green',13,'Feb 1'],['An Absolutely Remarkable Thing','Hank Green',12,'Feb 1'],['Klara and the Sun','Kazuo Ishiguro',12,'Feb 1']],
  fix_types:[['Missing language tag',512,PAL.brass],['Bad XML declaration',388,PAL.verd],['Stray img tags',241,PAL.madder],['Body ID links',129,PAL.lapis],['Encoding',72,PAL.moss]],
  top_enforced:[['The Name of the Wind',4],['Mythos',2],['Medusa',2],['Jonathan Strange & Mr Norrell',2],['Shock & Awe',2],['Touch & Geaux',2],['Goodbye Paradise',1]],
  flows:[['EPUB','EPUB',150],['MOBI','EPUB',31],['AZW3','EPUB',14],['PDF','EPUB',8],['CBZ','EPUB',4],['TXT','EPUB',3],['HTML','EPUB',1],['RTF','EPUB',1]],
  flowColor:{EPUB:PAL.brass,MOBI:PAL.verd,AZW3:PAL.madder,PDF:PAL.lapis,CBZ:PAL.moss,TXT:PAL.heather,HTML:PAL.copper,RTF:PAL.sky}
 },
 api:{
  usage:[['Kobo Sync',1418,PAL.moss],['Web UI',806,PAL.brass],['OPDS Feed',532,PAL.copper],['Email Delivery',21,PAL.madder]],
  endpoints:[['/kobo/v1/library/sync','Kobo',812,'2m ago'],['/kobo/v1/library/<id>/state','Kobo',402,'2m ago'],['/opds/new','OPDS',211,'1h ago'],['/opds/search','OPDS',176,'3h ago'],['/kobo/download/<id>','Kobo',143,'5h ago'],['/download/<id>/epub','Downloads',96,'18m ago'],['/read/<id>','Reading',188,'4m ago'],['/search','Search',117,'21m ago'],['/login','Authentication',142,'4m ago'],['/opds/hot','OPDS',145,'1d ago'],['/send/<id>/kepub','Email',21,'2d ago'],['/kobo/v1/initialization','Kobo',61,'2m ago']],
  catColor:{Kobo:PAL.moss,OPDS:PAL.copper,Downloads:PAL.brass,Reading:PAL.verd,Search:PAL.heather,Authentication:PAL.lapis,Email:PAL.madder},
  timing:[...Array(7)].map((_,dow)=>[...Array(24)].map((_,h)=>{const nightSync=h>=1&&h<=4?9:0,eve=Math.exp(-((h-22)**2)/5)*16,commute=Math.exp(-((h-8)**2)/1)*(dow%6?10:2);return Math.max(0,Math.round((nightSync+eve+commute+2)*(.6+rng()*.8)))}))
 },
 system:{
  streams:[['Imports',PAL.brass,'imports'],['Conversions',PAL.verd,'conversions'],['Enforcement',PAL.lapis,'enforcement'],['EPUB fixes',PAL.heather,'epub_fixer']].map(([name,color,tab])=>({name,color,tab,days:DAYS.map((d,i)=>tab==='epub_fixer'?ri(0,9)+([5,19].includes(i)?30:0):tab==='enforcement'?(rng()<.45?ri(1,8):0):tab==='imports'?(rng()<.4?ri(1,5):0):(rng()<.3?ri(1,4):0))})),
  log:[['21:14','imports','Klara and the Sun.mobi','backed up'],['21:14','conversions','Klara and the Sun: MOBI → EPUB','ok'],['21:14','epub_fixer','Klara and the Sun.epub','3 fixes'],['19:02','enforcement','Piranesi, Susanna Clarke','metadata edit'],['16:40','imports','Project Hail Mary.epub','backed up'],['16:40','epub_fixer','Project Hail Mary.epub','1 fix'],['09:58','enforcement','Red Rising, Pierce Brown','cover change'],['Mon','conversions','Mythos: AZW3 → EPUB','failed: DRM']]
 }
};
STATS.activity.users.forEach(u=>u.spark=DAYS.map(()=>Math.round(u.events/30*(.3+rng()*1.4))));
const ACT_TOT={events:Object.keys(EVBASE).reduce((s,k)=>s+evTotal(k),0),logins:evTotal('LOGIN'),downloads:evTotal('DOWNLOAD'),reads:evTotal('READ'),searches:evTotal('SEARCH'),emails:evTotal('EMAIL'),kobo:evTotal('KOBO_SYNC'),opds:evTotal('OPDS_ACCESS'),active:5};
