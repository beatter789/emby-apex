var k=Object.defineProperty;var m=(e,r,t)=>r in e?k(e,r,{enumerable:!0,configurable:!0,writable:!0,value:t}):e[r]=t;var u=(e,r,t)=>m(e,typeof r!="symbol"?r+"":r,t);import{L as d}from"./mount-BQv7iwVb.js";/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const A=e=>e.replace(/([a-z0-9])([A-Z])/g,"$1-$2").toLowerCase();/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */var s={xmlns:"http://www.w3.org/2000/svg",width:24,height:24,viewBox:"0 0 24 24",fill:"none",stroke:"currentColor","stroke-width":2,"stroke-linecap":"round","stroke-linejoin":"round"};/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const b=({size:e,strokeWidth:r=2,absoluteStrokeWidth:t,color:o,iconNode:c,name:n,class:f,...a},{slots:i})=>d("svg",{...s,width:e||s.width,height:e||s.height,stroke:o||s.stroke,"stroke-width":t?Number(r)*24/Number(e):r,class:["lucide",`lucide-${A(n??"icon")}`],...a},[...c.map(w=>d(...w)),...i.default?[i.default()]:[]]);/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const p=(e,r)=>(t,{slots:o})=>d(b,{...t,iconNode:r,name:e},o);/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const v=p("CircleAlertIcon",[["circle",{cx:"12",cy:"12",r:"10",key:"1mglay"}],["line",{x1:"12",x2:"12",y1:"8",y2:"12",key:"1pkeuh"}],["line",{x1:"12",x2:"12.01",y1:"16",y2:"16",key:"4dfq90"}]]);/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const I=p("CircleCheckIcon",[["circle",{cx:"12",cy:"12",r:"10",key:"1mglay"}],["path",{d:"m9 12 2 2 4-4",key:"dzmm74"}]]);/**
 * @license lucide-vue-next v0.468.0 - ISC
 *
 * This source code is licensed under the ISC license.
 * See the LICENSE file in the root directory of this source tree.
 */const L=p("WifiOffIcon",[["path",{d:"M12 20h.01",key:"zekei9"}],["path",{d:"M8.5 16.429a5 5 0 0 1 7 0",key:"1bycff"}],["path",{d:"M5 12.859a10 10 0 0 1 5.17-2.69",key:"1dl1wf"}],["path",{d:"M19 12.859a10 10 0 0 0-2.007-1.523",key:"4k23kn"}],["path",{d:"M2 8.82a15 15 0 0 1 4.177-2.643",key:"1grhjp"}],["path",{d:"M22 8.82a15 15 0 0 0-11.288-3.764",key:"z3jwby"}],["path",{d:"m2 2 20 20",key:"1ooewy"}]]);class h extends Error{constructor(t,o,c=null){super(t);u(this,"status");u(this,"payload");this.name="ApiError",this.status=o,this.payload=c}}async function C(e){try{return await e.json()}catch{return null}}function E(e){const r=e.trim().replace(/^\/+/,"");return`/api/v1/${r.startsWith("api/v1/")?r.slice(7):r}`}function x(e,r){const t=r;if(!e.ok||(t==null?void 0:t.ok)!==!0){const o=typeof(t==null?void 0:t.error)=="string"?t.error:`请求失败（${e.status}）`;throw new h(o,e.status,r)}return t}const T=3e4;async function l(e,r,t){const o=new AbortController,c=()=>o.abort(t==null?void 0:t.reason);t!=null&&t.aborted?c():t==null||t.addEventListener("abort",c,{once:!0});let n=!1;const f=window.setTimeout(()=>{n=!0,o.abort()},T);try{const a=await fetch(E(e),{...r,signal:o.signal}),i=await C(a);if(o.signal.aborted)throw o.signal.reason;return x(a,i)}catch(a){throw n?new h(r.method?"请求超时，请先刷新确认操作结果。":"请求超时，请检查网络后重试。",0):a instanceof TypeError&&!(t!=null&&t.aborted)?new h("无法连接服务，请检查网络后重试。",0):a}finally{window.clearTimeout(f),t==null||t.removeEventListener("abort",c)}}function O(e,r){return l(e,{headers:{Accept:"application/json"},credentials:"same-origin"},r)}function y(e,r,t,o){return l(r,{method:e,headers:{Accept:"application/json","Content-Type":"application/json","X-CSRF-Token":o},credentials:"same-origin",body:JSON.stringify({...t,csrf_token:o})})}function S(e,r,t){return y("POST",e,r,t)}function $(e,r,t){return y("PATCH",e,r,t)}function P(e,r){return y("DELETE",e,{},r)}export{h as A,I as C,L as W,v as a,$ as b,p as c,P as d,O as g,S as p};
