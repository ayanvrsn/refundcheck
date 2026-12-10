import {createHash, createPublicKey, verify} from 'node:crypto';
import {readFileSync} from 'node:fs';
// Scheme from @defuse-protocol/one-click-sdk-typescript v0.1.26 and Tidepool's published maker key.
const alphabet='123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz';
const maker='U1Mu4u1nHnHmgABpCkfDGXt2FZj8k29UGqhkMAu4iWY';
function from58(s) {
 let n=0n;
 for(const c of s) {const d=alphabet.indexOf(c); if(d<0)throw Error('base58');n=n*58n+BigInt(d);}
 const h=n.toString(16);
 const pad=s.length-s.replace(/^1+/,'').length;
 return Buffer.concat([Buffer.alloc(pad),n ? Buffer.from(h.padStart(Math.ceil(h.length/2)*2,'0'),'hex') : Buffer.alloc(0)]);
}
function to58(buf) {
 let n=BigInt('0x'+buf.toString('hex')),s='';
 while(n){s=alphabet[Number(n%58n)]+s;n/=58n;}
 let p=0;while(p<buf.length&&buf[p]===0)p++;
 return '1'.repeat(p)+s;
}
const response=JSON.parse(readFileSync(process.argv[2] === '-' ? 0 : process.argv[2],'utf8'));
const req = response.quoteRequest;
const q = response.quote;
if (typeof req?.dry !== 'boolean' || !q || typeof response.timestamp !== 'string') {
 throw Error('Invalid Tidepool quote fields');
}
if (typeof response.signature !== 'string' || !/^ed25519:[1-9A-HJ-NP-Za-km-z]{64,88}$/.test(response.signature)) {
 throw Error('Invalid Ed25519 signature encoding');
}
const signature = from58(response.signature.slice('ed25519:'.length));
if (signature.length !== 64) throw Error('Invalid Ed25519 signature length');
const selected = {};
const reqs=['dry','swapType','slippageTolerance','originAsset','depositType','destinationAsset','amount','refundTo','refundType','recipient','recipientType','deadline'];
const optReq=['quoteWaitingTimeMs','referral','virtualChainRecipient','virtualChainRefundRecipient','customRecipientMsg'];
const amounts=['amountIn','amountInFormatted','amountInUsd','minAmountIn','amountOut','amountOutFormatted','amountOutUsd','minAmountOut'];
const extra=['depositAddress','depositMemo','deadline','timeWhenInactive','timeEstimate','refundFee','withdrawFee'];
for(const key of reqs)if(key in req)selected[key]=req[key];
for(const key of optReq)if(req[key])selected[key]=req[key];
for(const key of amounts)if(key in q)selected[key]=q[key];
// Keep Tidepool's signed projection. Unsigned dry response extras must never be used by callers.
// In a live quote a present response deadline overrides the request deadline in this projection.
if (!req.dry) {
 if (Object.hasOwn(q, 'deadline') && (typeof q.deadline !== 'string' || !q.deadline)) {
  throw Error('Invalid signed quote deadline');
 }
 for (const key of extra) if (q[key]) selected[key] = q[key];
}
selected.timestamp=response.timestamp;
const stable=JSON.stringify(Object.fromEntries(Object.entries(selected).sort(([a],[b])=>a<b?-1:a>b?1:0)));
const bytes=createHash('sha256').update(stable).digest();
const key=createPublicKey({key:Buffer.concat([Buffer.from('302a300506032b6570032100','hex'),from58(maker)]),format:'der',type:'spki'});
if(!verify(null,Buffer.from(to58(bytes)),key,signature))throw Error('Invalid Tidepool maker quote signature');
console.log('Valid Tidepool maker quote signature.');
