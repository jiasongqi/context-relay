const {chromium}=require('playwright-core');
(async()=>{
 const browser=await chromium.launch({channel:"msedge",headless:true});
 try{
 const page=await browser.newPage();
 await page.goto("http://127.0.0.1:8741");
 await page.getByText("RELAY-001",{exact:true}).waitFor({timeout:7000});
 await page.getByText("最近一次工作区快照").waitFor();
 await page.getByText("仅看需复验",{exact:false}).click();
 await page.getByText("显示全部任务",{exact:false}).click();
 const activity=await (await page.request.get("http://127.0.0.1:8741/activity")).json();
 await page.getByText("Google Antigravity",{exact:true}).waitFor({timeout:5000});
 if(activity.sessions.length>1){
   await page.locator(".activity summary").click();
   const titles=await page.locator(".activity strong").allTextContents();
   if(!titles.every((title,i)=>title===(activity.sessions[i].title||"未命名会话")) || titles.length!==activity.sessions.length)throw Error("Session mismatch");
   console.log("Verified session titles:",titles.length);
 }
 await page.locator("article summary").first().click();
 await page.locator("article details[open]").waitFor();
 await page.getByRole("textbox").fill("___missing");
 await page.getByText("没有匹配的任务").waitFor();
 await page.getByRole("textbox").fill("");
 await page.setViewportSize({width:390,height:800});
 await page.getByRole("button",{name:"刷新",exact:true}).click();
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error("overflow");
 console.log("Dashboard history, search, mobile layout and refresh passed");
 }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1})
