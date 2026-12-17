const {chromium} = require("@playwright/test");
const assert = require("node:assert/strict");
const {pathToFileURL} = require("node:url");
const path = require("node:path");

async function test(){
  const browser = await chromium.launch(process.env.EDGE ? {channel:"msedge"} : {});
  try {
    for(const width of [390,1366]){
      const page = await browser.newPage({viewport:{width,height:940}});
      const errors = [];
      page.on("pageerror",e=>errors.push(e.message));
      await page.goto(process.env.SITE_URL || pathToFileURL(path.resolve("build/site/index.html")).href);
      await page.waitForSelector(".review",{timeout:10000});
      if(process.env.PREVIEW) await page.screenshot({path:"../oc"+width+".png"});
      assert.equal(await page.locator("#count").innerText(),"50");
      await page.click(".tabs a:nth-child(2)");
      await page.waitForSelector(".SKIPPED");
      for(const [filter,count] of [["pilot",3],["diff",3],["both",25],["partial",9]]){
        await page.selectOption("#filter",filter);
        await page.waitForFunction(n=>document.querySelector("#count").innerText===String(n),count);
      }
      await page.selectOption("#filter","all");
      await page.fill("#find","xyz_none");
      await page.waitForSelector("#detail h2:text('No matching')");
      await page.fill("#find","doxorubicin");
      await page.waitForSelector("#detail h3:text('Incomplete')");
      await page.fill("#find","");
      const result = await page.evaluate(async()=>{
        let claims=0, views=0, reviewed=0;
        for(const p of audit.pairs)for(const m of ["full","no_verifier"]){
          history.replaceState(null,"","#"+p.id+"/"+m);
          window.dispatchEvent(new Event("hashchange"));
          if(!document.querySelector("#detail .row a").href.endsWith(m+"/"+p.id+".md"))throw Error(p.id);
          if(document.documentElement.scrollWidth>innerWidth)throw Error("overflow "+p.id);
          if(document.querySelectorAll(".badge").length!==p[m].claims.length)throw Error("claims "+p.id);
          claims+=document.querySelectorAll(".badge").length;
          reviewed+=document.querySelectorAll(".review").length;
          views++;
        }
        return {claims,views,reviewed};
      });
      assert.deepEqual(result,{claims:128,views:100,reviewed:6});
      assert.deepEqual(errors,[]);
      console.log(width,result);
      await page.close();
    }
  }finally{await browser.close();}
}
test().catch(e=>{console.error(e);process.exitCode=1;});
