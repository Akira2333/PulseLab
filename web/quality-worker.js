"use strict";
importScripts('/quality-metrics.js');
onmessage=({data})=>{
 try{postMessage({report:self.QualityMetrics.analyze(data.a,data.b,data.roi)})}
 catch(e){postMessage({error:e.message})}
};
