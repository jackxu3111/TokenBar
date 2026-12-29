using System;
using System.Drawing;
using System.Collections.Generic;
using System.Linq;
using System.Windows.Forms;

namespace TokenBar {
    sealed class PriceEditor : Form {
        public string Model { get; private set; }
        public double[] Values { get; private set; }

        public PriceEditor(Snapshot data, Dictionary<string,double[]> custom) {
            Text="模型定价 · 美元 / 百万 Token";
            StartPosition=FormStartPosition.CenterParent;
            FormBorderStyle=FormBorderStyle.FixedDialog;
            MinimizeBox=MaximizeBox=false;
            Font=new Font("Microsoft YaHei UI",9);
            AutoScaleMode=AutoScaleMode.None;
            ClientSize=new Size(466,230);
            var keys=new[]{"*"}.Concat(data.rows.Select(r=>(string)r[2]).Distinct().OrderBy(k=>k)).ToArray();
            var picker=new ComboBox{Left=18,Top=18,Width=430,DropDownStyle=ComboBoxStyle.DropDownList};
            picker.Items.AddRange(keys.Select(k=>k=="*"?"未匹配模型 · 统一兜底价格":k).ToArray());
            Controls.Add(picker);
            var edits=new NumericUpDown[4];
            for(int i=0; i<4; i++){
                Controls.Add(new Label{Left=18+110*i,Top=64,Width=100,Text=new[]{"输入","输出","缓存读取","缓存写入"}[i]});
                edits[i]=new NumericUpDown{Left=18+110*i,Top=90,Width=100,DecimalPlaces=6,Maximum=1000000,Increment=0.01m};
                Controls.Add(edits[i]);
            }
            var note=new Label{Left=18,Top=126,Width=430,Height=42};
            Controls.Add(note);
            picker.SelectedIndexChanged+=(s,e)=>{
                Model=keys[picker.SelectedIndex];
                string target;
                double[] rates;
                bool own=custom.TryGetValue(Model,out rates);
                if(!own && !(data.aliases.TryGetValue(Model,out target) && custom.TryGetValue(target,out rates))
                    && !data.prices.TryGetValue(Model,out rates) && !custom.TryGetValue("*",out rates))
                    rates=data.prices["*"];
                for(int i=0;i<4;i++) edits[i].Value=Math.Min(1000000m,(decimal)rates[i]);
                note.Text=(own?"自定义价":data.prices.ContainsKey(Model)?"参考价":"统一价")+" · 保存后按新价格重算历史，估值不等于实际账单。";
            };
            picker.SelectedIndex=0;
            var reset=new Button{Text="恢复默认",Left=18,Top=179,Width=110,Height=32};
            reset.Click+=(s,e)=>{Values=null;DialogResult=DialogResult.OK;};
            var save=new Button{Text="保存单价",Left=337,Top=179,Width=110,Height=32};
            save.Click+=(s,e)=>{Values=edits.Select(x=>(double)x.Value).ToArray();DialogResult=DialogResult.OK;};
            Controls.Add(reset);Controls.Add(save);
            using(var g=CreateGraphics())Scale(new SizeF(g.DpiX/96f,g.DpiY/96f));
        }
    }
}
