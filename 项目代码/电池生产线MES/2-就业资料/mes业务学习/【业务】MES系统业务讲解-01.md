# 衢州鹏辉电池MES系统业务讲义(第一部分)

> **面向**: Java开发工程师面试准备  
> **目标**: 系统掌握锂电池MES核心业务,能在面试中流畅表达  

---

## 第一章：MES系统快速入门

### 1.1 什么是MES系统?

**MES**(Manufacturing Execution System) = **制造执行系统**

**通俗理解**:

- **ERP** → 老板(下达生产订单,管钱)

- **MES** → 车间主任(具体执行生产,管人管物)  

- **设备** → 工人(实际干活)

  ![image-20251120200247236](C:/Users/Administrator/AppData/Roaming/Typora/typora-user-images/image-20251120200247236.png)

### 1.2 项目背景一句话

客户衢州鹏辉做锂电池,原来手工记录,质量追溯困难。国家要求电池行业全程追溯,所以上MES系统,实现从原材料到成品的数据化管理。

**效果**: 批次追溯从几小时缩短到几分钟,库存准确率从85%提到99%。

### 1.3 电池生产流程(必须理解)

```
【前段】配料 → 涂布 → 辊压 → 模切
           ↓      ↓      ↓      ↓
         浆料   极片   压实   卷料

【中段】卷绕 → 装配 → 注液 → 封口  
           ↓      ↓      ↓      ↓
         卷芯   电芯   注液   密封

【后段】化成 → 分容 → 分档 → 包装
           ↓      ↓      ↓      ↓
         激活   测容量  分等级  装箱
```

学习视频：https://www.bilibili.com/video/BV17xz1YcE8A/?spm_id_from=333.337.search-card.all.click&vd_source=0b42caf0df6fdccdee3cdb9782b13ee0

**关键术语**(面试必考):

| 术语 | 解释 | 为什么重要 |
|------|------|-----------|
| **极片** | 涂布在铝箔/铜箔上的电极材料 | 电池核心材料 |
| **卷芯** | 正负极片+隔膜卷绕成的圆柱体 | 电池雏形 |
| **OCV** | 开路电压(Open Circuit Voltage) | 质量检测关键参数 |
| **化成** | 第一次充放电,激活电池 | 让电池"活"起来 |
| **分容** | 测试电池容量 | 确定性能等级 |
| **分档** | 根据电压/内阻/容量分等级 | A品/B品分类 |

---

## 第二章：系统对接架构(重点)

### 2.1 MES在整个系统中的位置

```
      ┌──────────┐
      │  U9 ERP  │ ← 老板(下订单)
      └─────┬────┘
            │ ①生产订单 ②完工回传
            ↓
      ┌─────────┐
      │   MES   │ ← 车间主任(执行生产)
      └─────┬───┘
            │
    ┌───────┼───────┬───────┐
    ↓       ↓       ↓       ↓
 设备    立库WMS   PDA   条码打印机
```

### 2.2 ⭐MES与U9 ERP对接(高频面试)

#### 对接内容

| 方向 | 数据 | 说明 |
|------|------|------|
| **ERP→MES** | 生产订单(MO) | PMC下达生产任务 |
| **ERP→MES** | 物料清单(BOM) | 生产需要的物料 |
| **MES→ERP** | 完工报告 | 生产了多少 |
| **MES→ERP** | 发料单 | 领了哪些料 |
| **MES→ERP** | 退料单 | 退回的料 |

#### 下仓流程(面试常问)

```
包装打包完成
    ↓
① 扫码卡板号
    ↓
② MES完工入库
    ↓
③ 自动报送U9
    ↓
④ U9仓库接收
    ↓
⑤ 自动审核完成
```

**代码示例**:

```java
// 完工入库并报送U9
public JSONObject completeAndStore(String palletNo, String moNo) {
    // 1. 校验卡板
    if (!validatePallet(palletNo)) {
        return error("卡板异常");
    }
    
    // 2. 生成完工报告
    String reportNo = generateReport(moNo, palletNo);
    
    // 3. 报送U9
    JSONObject u9Data = new JSONObject();
    u9Data.put("DocNo", reportNo);
    u9Data.put("MO", moNo);
    u9Data.put("Qty", getPalletQty(palletNo));
    
    callU9WebService("ProductionReceipt", u9Data);
    
    // 4. 更新MES库存
    updateInventory(palletNo, "已入库");
    
    return success();
}
```

### 2.3 ⭐MES与立库WMS对接(技术亮点)

立库就是**自动化立体仓库**,堆垛机自动存取,不需人工搬运。

#### 入库流程图

```
立库入口扫码
    ↓
查询物料信息
 ├有→ 收料上架校验
 └无→ 向MES申请(searchItemForWMS.action)
    ↓
保存托盘信息(saveTableInfoForWMS.action)
    ↓
等待IQC质检
 ├合格→ 入库上架
 └不合格→ 线下处理
    ↓
查询库位(getInfoForQueryByCodeForWMS.action)
    ↓
保存入库(inboundTableInfoForWMS.action)
    ↓
立库自动上架
```

#### 关键接口

| 接口 | 用途 | 调用时机 |
|------|------|---------|
| `searchItemForWMS.action` | 查物料基础信息 | 扫码物料不存在时 |
| `getInfoByCodeForWMS.action` | 校验托盘条码 | 收料上架前 |
| `saveTableInfoForWMS.action` | 保存托盘信息 | 校验通过后 |
| `inboundTableInfoForWMS.action` | 保存入库记录 | 确定库位后 |
| `getProduceIssueInfoForWMS.action` | 获取拣货任务 | 生产领料时 |
| `saveProduceIssueInfoForWMS.action` | 保存拣货数据 | 拣货完成后 |

**代码示例**:

```java
// 立库入库(状态机模式)
public JSONObject warehouseInbound(String palletCode) {
    // 1. 校验托盘
    JSONObject check = checkPallet(palletCode);
    if (!check.optBoolean("success")) {
        return error("托盘校验失败");
    }
    
    // 2. 保存托盘信息
    String tableId = savePalletInfo(palletCode);
    
    // 3. 等待IQC质检
    String iqcStatus = waitForIQC(tableId);
    if (!"合格".equals(iqcStatus)) {
        return error("IQC不合格");
    }
    
    // 4. 查询可用库位
    String location = findAvailableLocation(palletCode);
    
    // 5. 保存入库记录
    String inboundNo = saveInboundRecord(palletCode, location);
    
    // 6. 通知立库上架
    notifyWMS("putaway", inboundNo, location);
    
    return success();
}
```

### 2.4 MES与设备对接(硬件通信)

#### 对接方式

| 设备 | 通信方式 | 说明 |  |
|------|---------|------|------|
| 内阻仪 | 串口RS232/485 | 波特率115200,采集电压内阻 | https://www.bilibili.com/video/BV1rJ4m1u7ci/?spm_id_from=333.337.search-card.all.click&vd_source=0b42caf0df6fdccdee3cdb9782b13ee0 |
| 分选机 | TCP/IP | 分档结果上传 | https://www.bilibili.com/video/BV1mX4y1W7MV/?spm_id_from=333.337.search-card.all.click&vd_source=0b42caf0df6fdccdee3cdb9782b13ee0 |
| 涂布机 | OPC UA | 设备参数监控 | https://www.bilibili.com/video/BV1PCsozmExK/?spm_id_from=333.337.search-card.all.click&vd_source=0b42caf0df6fdccdee3cdb9782b13ee0 |
| 打印机 | HTTP | 打印物料标签 |  |

#### PACK测试工具(项目经验亮点)

https://www.bilibili.com/video/BV1rg4y1p7b9/?spm_id_from=333.337.search-card.all.click&vd_source=0b42caf0df6fdccdee3cdb9782b13ee0

**配置文件**:

```ini
[basicConf]
api_url=10.20.2.244:8100
validate_sfc_url=/mes/pack/packAPI!validateChildSfcAndAddTable.action
save_url=/mes/pack/packAPI!doSaveBindModuleAndCell.action
# 工序编号(QZ=衢州,P=PACK,BD=绑定,01=设备号)
operationNo=QZ-P0BD01

[advancedConf]
baudrate=115200      # 波特率
maxReadTimes=5       # 最大重试
readDelayTime=0.8    # 每次间隔
```

**Python代码**:

```python
import serial
import requests

def test_cell(cell_code, module_code):
    """测试电芯并绑定模组"""
    # 1. 校验电芯
    if not validate_cell(cell_code):
        return False, "电芯校验失败"
    
    # 2. 串口采集数据(带重试)
    ocv, resistance = read_from_device()
    if not ocv:
        return False, "设备读取失败"
    
    # 3. 保存绑定
    save_binding(cell_code, module_code, ocv, resistance)
    
    return True, "成功"

def read_from_device():
    """从内阻仪读取(带重试机制)"""
    for i in range(5):  # 最多5次
        try:
            ser = serial.Serial('COM1', 115200, timeout=1)
            ser.write(b'READ\r\n')
            time.sleep(0.8)
            
            data = ser.readline().decode()
            if data:
                # 解析"OCV:3.652V,R:15.3mΩ"
                ocv = float(data.split(',')[0].split(':')[1].replace('V',''))
                r = float(data.split(',')[1].split(':')[1].replace('mΩ',''))
                return ocv, r
        except:
            continue
    return None, None
```

**技术亮点**(面试这么讲):

```
"我开发了PACK段测试工具,通过串口连内阻仪采集数据。
难点是车间干扰大,串口经常丢数据。

我设计了动态重试策略:
- 最多重试5次
- 每次间隔0.8秒
- 根据设备响应时间自动调整延迟参数

把数据采集成功率从70%提到98%以上。"
```

---

## 第三章：核心业务模块

### 3.1 批次管控(最重要)

批次管控是电池行业**核心需求**,也是**系统最复杂的业务**。

#### 什么是批次?

批次就是PMC下达生产订单时指定的**生产批号**。

例子:
```
生产订单: MO-2023100001
批次号: 202310-A
产品: 18650-2500mAh电池
数量: 10000颗
```

#### 为什么需要批次管控?

```
1. 国家强制要求:电池行业必须全程可追溯
2. 质量问题定位:某批电池有问题,能查到哪批原料
3. 成本核算:财务要求按批次核算成本
```

#### 批次管控难点

```
【问题】电池生产工序多,容易跨批次

配料房 → 做100kg浆料,批次A
涂布机 → 用了80kg批次A,还剩20kg
        切换生产批次B
        又用了20kg批次A + 60kg批次B
        
问题:涂布的极片算哪个批次?
```

#### 不同工序的批次策略

| 工序 | 策略 | 原因 |
|------|------|------|
| 配料 | **强制批次**,不允许跨批 | 浆料配方影响质量 |
| 涂布 | **允许跨批**,记录浆料批次 | 浆料有剩余不能浪费 |
| 模切 | **先进先出窗口**(可配时间差) | 极片有保质期 |
| 卷绕 | **允许跨批**,用正极片批次 | 极片有报废必定跨批 |
| 盖板刻码 | **强制批次**,PMC指定 | 刻字后不能改 |
| 化成/分容库 | **限制批次数**(最多3批) | 库内批次太多混乱 |
| 包装 | **严格校验** | 最后一关不能错 |

#### 配料-涂布批次管控(重点)

**问题1**: 配料房选择错误批次

```
风险: PMC排了3个批次(A/B/C),都未关闭,
     操作员可能选错

方案:
1. 系统自动推荐当前应做的批次
2. 选择非推荐批次必须输入原因+拍照
3. 班长审核后才能生产
```

**问题2**: 涂布是否允许跨批次用浆料?

```
方案(系统配置):
┌────────────────────┐
│ 浆料跨批控制        │
├────────────────────┤
│ □ 严格:不允许跨批   │
│ ☑ 允许:记录跨批信息 │
│                    │
│ 跨批时需要:        │
│ 1.记录新旧批次比例  │
│ 2.工艺主管审批     │
│ 3.极片标记"混批"   │
└────────────────────┘
```

**代码实现**:

```java
// 涂布机上料批次校验
public JSONObject loadSlurry(String machineNo, String slurryCode) {
    // 1. 获取机台当前批次
    String currentBatch = getMachineBatch(machineNo);
    
    // 2. 获取浆料批次
    String slurryBatch = getSlurryBatch(slurryCode);
    
    // 3. 判断是否跨批
    if (!currentBatch.equals(slurryBatch)) {
        // 查询是否允许跨批
        boolean allow = getConfig("ALLOW_CROSS_BATCH");
        
        if (!allow) {
            return error("当前批次" + currentBatch + 
                       ",浆料批次" + slurryBatch + ",不允许跨批!");
        }
        
        // 允许跨批,需记录
        recordCrossBatch(machineNo, slurryCode, 
                        currentBatch, slurryBatch);
        
        return warning("跨批使用,请主管审批");
    }
    
    return success("批次一致");
}
```

### 3.2 先进先出管控(FIFO)

#### 为什么要先进先出?

```
1. 物料有保质期(极片氧化、隔膜老化)
2. 批次追溯要求(先进先出批次清晰)
3. 成本核算(财务要求)
```

#### 先进先出算法

**简单版**(按时间):

```java
// 按入库时间排序
public List<MaterialLot> getSimpleFIFO(String materialCode) {
    return inventoryMapper.selectList(
        new QueryWrapper<Inventory>()
            .eq("material_code", materialCode)
            .gt("qty", 0)
            .orderByAsc("inbound_time")  // 升序
    );
}
```

**复杂版**(加权评分):

```java
// 综合考虑:时间、保质期、库位距离、批次完整性
public List<MaterialLot> getWeightedFIFO(String code, int need) {
    List<Inventory> list = getAllInventory(code);
    
    for (Inventory inv : list) {
        double score = 0;
        
        // 1. 入库时间(50%权重)
        long days = getDaysSinceInbound(inv);
        score += (days / 30.0) * 50;
        
        // 2. 保质期(30%权重)
        double shelfRatio = getShelfLifeRatio(inv);
        score += (1 - shelfRatio) * 30;
        
        // 3. 库位距离(10%权重)
        double distance = getDistance(inv.getLocation());
        score += (1 - distance/100) * 10;
        
        // 4. 批次完整性(10%权重)
        if (inv.getQty() >= need) {
            score += 10;
        }
        
        inv.setScore(score);
    }
    
    // 按得分降序
    list.sort((a,b) -> Double.compare(b.getScore(), a.getScore()));
    return list;
}
```

#### 卷绕先进先出(实际应用)

**配置界面**:

```
┌────────────────────┐
│ 卷绕先进先出配置    │
├────────────────────┤
│ 线体: A线          │
│ 工序: 卷绕         │
│                    │
│ ☑ 启用先进先出     │
│ ☑ 启用时间窗口     │
│   窗口: [24]小时   │
│                    │
│ □ MK卷料不受限     │
│ ☑ 冻结卷料不允许   │
└────────────────────┘
```

**代码实现**:

```java
// 卷绕上料校验
public JSONObject validateCoil(String machineNo, String coilCode) {
    CoilInfo coil = getCoilInfo(coilCode);
    
    // 1. 判断是否冻结
    if ("冻结".equals(coil.getStatus())) {
        return error("卷料已冻结!");
    }
    
    // 2. 判断是否MK(不良品)
    if (coil.isMK()) {
        return error("MK卷料不允许上料!");
    }
    
    // 3. 先进先出校验
    boolean fifo = getConfig(machineNo, "FIFO_ENABLED");
    if (fifo) {
        // 查询推荐卷料
        List<String> recommend = getRecommendCoils(machineNo);
        
        if (!recommend.contains(coilCode)) {
            // 查询是否在时间窗口内
            int window = getConfig(machineNo, "FIFO_WINDOW_HOURS");
            if (!isInWindow(coil, window)) {
                return error("先进先出失败!请用:\n" + 
                           String.join("\n", recommend));
            }
        }
    }
    
    return success();
}
```

### 3.3 卷绕流程管控(复杂业务)

卷绕是**MO批次计量的起点**,业务逻辑最复杂。

#### 卷绕工序说明

```
输入: 正极片卷料 + 负极片卷料 + 隔膜
输出: 卷芯(电池雏形)

步骤:
1. 选择生产工单(MO)
2. 扫码正负极片、隔膜
3. 设备自动卷绕
4. 产出卷芯条码
```

#### 混线/非混线模式

**什么是混线?**

```
混线:   同一台机可做不同型号产品
非混线: 一台机只能做一个型号
```

**工单获取逻辑**:

```
扫码正极片
    ↓
查询正极片的父MO
    ↓
校验正极片与机台是否同线别?
 ├是→ 查询正极片父MO
 └否→ 取设备上绑定的工单
```

**代码实现**:

```java
// 卷绕工单获取
public String getWindingMO(String machineNo, String anodeCoil) {
    // 1. 获取线体配置
    boolean mixMode = getConfig(machineNo, "MIX_LINE_MODE");
    
    if (!mixMode) {
        // 非混线:直接取设备工单
        return getMachineMO(machineNo);
    }
    
    // 2. 混线模式:根据极片查工单
    String anodeMO = getAnodeParentMO(anodeCoil);
    
    // 校验是否同线别
    String machineLine = getMachineLine(machineNo);
    String anodeLine = getMOLine(anodeMO);
    
    if (machineLine.equals(anodeLine)) {
        return anodeMO;  // 同线别,用极片MO
    } else {
        return getMachineMO(machineNo);  // 不同线别,用设备MO
    }
}
```

#### 卷绕接口处理流程(重点,建议背)

```
开始
  ↓
①采集DC数据(设备上传)
  ↓
校验:序列异常、设备缺失?
 ├是→ SHUTDOWN
 └否↓
②获取工单(混线/非混线模式)
  ↓
③扫码不良校验(极片是否NG?)
 ├是→ SHUTDOWN
 └否↓
④获取上一个卷芯的上料批次
  ↓
⑤产品参数管控(电压内阻)
 ├不合格→ PICK(挑出)
 └合格↓
⑥重码校验(卷芯条码重复?)
 ├重复→ PICK
 └正常↓
⑦OH数据校验(设备数据完整性)
 ├异常→ SHUTDOWN
 └正常↓
⑧创建流程(创建SFC)
 ├工单异常→ SHUTDOWN
 └正常↓
⑨短路自动打marking
  ↓
⑩扣料(消耗极片库存)
 ├库存不足→ SHUTDOWN
 └正常↓
⑪产品参数管控(二次校验)
 ├不合格→ 覆写DC_RESULT,PICK
 └合格↓
⑫总结果判定
 ├不良→ 不良品登记
 └良品↓
⑬过站(完成工序)
  ↓
⑭统计正常投入数量
  ↓
结束
```

### 3.4 分选机自动绑盘(自动化亮点)

分选机是**后段包装自动化设备**,业务很有特色。

#### 业务场景

```
电芯分容完成后装箱:
1. 按档位分类(A/B/C品)
2. 分选机自动抓取电芯放箱
3. 每箱50颗,装满换箱
4. 每栈板放4箱,装满换盘
```

#### 自动绑盘流程

```
①MES预制箱唛号(按班次)
    ↓
②栏位底层放箱时
    ↓
  员工扫码箱唛号与栏位绑定
  (先放卡板再绑定)
    ↓
③员工入料
    ↓
  扫码箱唛号与层级标号绑定
  (告诉机器哪层放了哪个箱子)
    ↓
④机械手自动取泡沫棉时
    ↓
  根据入料记忆获取箱唛号
  (机器知道取哪层=取哪箱)
    ↓
⑤机械手每次抓5PCS电芯时
    ↓
  上报:档位、栏位、箱唛号
    ↓
⑥每个箱唛装满时
    ↓
  报送MES做关箱动作
    ↓
⑦整个栈板装完时
    ↓
  将栏位、栈板、所有箱唛、所有电芯
  一次性报送MES
    ↓
  MES自动打印栈板标签
```

#### 技术要点

**泡沫棉出入料记忆板**:

```
【设备界面】
层级  箱唛    操作
─────────────────
5层  BOX9  [删除]
4层  BOX8  [删除]
3层  BOX7  [删除]
2层  BOX6  [删除]
1层  BOX5  [删除]
```

**绑定板展示**:

```
【MES界面】
栏位   箱唛       数量
──────────────────
A-A1  BOX1/50  (已满)
A-A2  BOX2/50  (已满)
A-A3  BOX3/50  (已满)
──────────────────
A-A4  BOX4/50  (已满)
A-A5  BOX5/50  (已满)
A-A6  BOX6/20  (装箱中)
```

**关键配置**:

```
1. 设备可设置箱唛规格数量(如50颗/箱)
2. 设备升级记忆软件模块,能识别电芯码
3. 人为取走电芯需删除记忆位数据(防呆)
4. MES控制停机的响应步骤
```

#### OQC质检策略

```
包装完成后,MES下达抽检任务:

1. 抽检箱唛与电芯实物一致性
   → 扫箱唛,随机抽3颗电芯,扫码对比
   
2. 抽检电芯档位是否混装
   → 标A品箱,不能有B品电芯
   
3. 抽检箱唛档位是否混装
   → 栈板上不能有不同档位的箱
```

---

## 第四章：技术难点与亮点

### 4.1 批次追溯算法(核心价值)

批次追溯是MES的**核心价值**,也是**技术难点**。

#### 追溯需求

```
客户投诉:某批电池容量不足

需要查:
1. 用的哪批原材料?(正极材料、负极材料...)
2. 每道工序的生产参数?(涂布厚度、辊压压力...)
3. 哪些设备生产的?(设备号、操作员、时间)
4. 质检数据?(OCV、内阻、容量)
5. 同批次还有哪些电池?(召回范围)
```

#### 追溯数据模型

**简单模型**(一对多):

```
原材料A → 极片B → 卷芯C → 电芯D
```

这种太简单,**不适合电池行业**。

**复杂模型**(多对多图):

```
    原材料A ─┐
             ├→ 浆料1 ─┐
    原材料B ─┘         ├→ 极片X ─┐
                       │         ├→ 卷芯M
    原材料C ─┐         │         │
             ├→ 浆料2 ─┘ 极片Y ─┘
    原材料D ─┘
```

真实情况:

- 一批浆料可能用多批原材料
- 一批极片可能用多批浆料
- 一个卷芯可能用多批极片

#### 追溯算法

**数据结构**(图):

```java
// 批次追溯图节点
public class TraceNode {
    private String batchNo;        // 批次号
    private String materialCode;   // 物料编码
    private String processType;    // 工序
    private Date productTime;      // 生产时间
    
    private List<TraceNode> parents;   // 上游
    private List<TraceNode> children;  // 下游
}

// 批次追溯图
public class TraceGraph {
    private Map<String, TraceNode> nodes;
    
    // 正向追溯:原材料→成品
    public List<String> traceForward(String start) {
        return dfsForward(nodes.get(start), new ArrayList<>());
    }
    
    // 反向追溯:成品→原材料
    public List<String> traceBackward(String end) {
        return dfsBackward(nodes.get(end), new ArrayList<>());
    }
    
    // 深度优先遍历(正向)
    private List<String> dfsForward(TraceNode node, 
                                    List<String> visited) {
        if (node == null || visited.contains(node.getBatchNo())) {
            return visited;
        }
        
        visited.add(node.getBatchNo());
        
        for (TraceNode child : node.getChildren()) {
            dfsForward(child, visited);
        }
        
        return visited;
    }
}
```

**查询优化**(加索引):

```sql
-- 批次关系表
CREATE TABLE t_batch_relation (
    id BIGINT PRIMARY KEY,
    parent_batch VARCHAR(50),  -- 父批次
    child_batch VARCHAR(50),   -- 子批次
    relation_type VARCHAR(20), -- 关系类型
    qty DECIMAL(18,2),         -- 数量
    create_time DATETIME
);

-- 索引
CREATE INDEX idx_parent ON t_batch_relation(parent_batch);
CREATE INDEX idx_child ON t_batch_relation(child_batch);

-- 反向追溯(成品→原材料)
WITH RECURSIVE trace AS (
    -- 起点:成品批次
    SELECT parent_batch, child_batch, 1 as level
    FROM t_batch_relation
    WHERE child_batch = '202310-A-001'
    
    UNION ALL
    
    -- 递归:查上游
    SELECT r.parent_batch, r.child_batch, t.level + 1
    FROM t_batch_relation r
    INNER JOIN trace t ON r.child_batch = t.parent_batch
    WHERE t.level < 10  -- 限制深度
)
SELECT * FROM trace;
```

### 4.2 设备数据采集容错机制(技术亮点)

这是**硬件对接难点**,也是**面试亮点**。

#### 问题分析

```
车间环境问题:
- 电磁干扰大(大电机、变频器)
- 温度高、湿度大
- 线缆老化

导致:
- 串口丢数据
- 通信超时
- 数据乱码
```

#### 解决方案

**1. 动态重试策略**

```python
class AdaptiveRetry:
    """自适应重试"""
    
    def __init__(self):
        self.success_rate = []  # 成功率历史
        self.delay_time = 0.5   # 初始延迟
        
    def read_with_retry(self, max_retry=5):
        """带重试的读取"""
        retry_count = 0
        
        while retry_count < max_retry:
            try:
                # 动态调整延迟
                delay = self.get_adaptive_delay()
                time.sleep(delay)
                
                # 读取数据
                data = self.serial_read()
                
                if self.validate_data(data):
                    self.record_success()
                    return data
                    
            except Exception as e:
                retry_count += 1
                self.record_failure()
                
        return None
    
    def get_adaptive_delay(self):
        """根据成功率调整延迟"""
        if len(self.success_rate) < 10:
            return self.delay_time
            
        # 最近10次成功率
        rate = sum(self.success_rate[-10:]) / 10
        
        if rate < 0.7:
            # 成功率低,增加延迟
            self.delay_time = min(self.delay_time * 1.2, 2.0)
        elif rate > 0.9:
            # 成功率高,减少延迟
            self.delay_time = max(self.delay_time * 0.9, 0.3)
            
        return self.delay_time
```

**2. 数据校验机制**

```python
def validate_data(self, data):
    """数据校验"""
    # 1. 格式校验
    if not re.match(r'OCV:[\d\.]+V,R:[\d\.]+mΩ', data):
        return False
    
    # 2. 范围校验
    ocv = float(re.search(r'OCV:([\d\.]+)', data).group(1))
    r = float(re.search(r'R:([\d\.]+)', data).group(1))
    
    if not (2.5 <= ocv <= 4.2):  # OCV范围
        return False
    if not (0 < r < 100):  # 内阻范围
        return False
    
    return True
```

**3. 异常数据处理**

```java
// 异常数据处理策略
public void handleAbnormal(String cellCode, 
                          double ocv, 
                          double resistance) {
    AbnormalType type = detectType(ocv, resistance);
    
    switch (type) {
        case OUT_OF_RANGE:
            // 超范围:重测3次
            retryTest(cellCode, 3);
            break;
            
        case ZERO_VALUE:
            // 零值:检查设备连接
            checkDeviceConnection();
            break;
            
        case FLUCTUATION:
            // 波动大:取平均值
            useAverageValue(cellCode);
            break;
            
        default:
            // 其他:人工判定
            manualCheck(cellCode);
    }
}
```

### 4.3 立库对接状态机(设计模式应用)

立库对接是**复杂异步流程**,用状态机管理。

#### 状态定义

```java
// 立库任务状态
public enum WMSTaskStatus {
    CREATED("已创建"),
    SENT_TO_WMS("已下发WMS"),
    WMS_EXECUTING("WMS执行中"),
    WMS_COMPLETED("WMS完成"),
    MES_CONFIRMED("MES确认"),
    COMPLETED("已完成"),
    FAILED("失败"),
    CANCELLED("已取消");
}
```

#### 状态机实现

```java
// 立库任务状态机
public class WMSTaskStateMachine {
    
    // 状态转换规则
    private Map<WMSTaskStatus, List<WMSTaskStatus>> transitions;
    
    public WMSTaskStateMachine() {
        transitions = new HashMap<>();
        // 定义允许的状态转换
        transitions.put(CREATED, 
            Arrays.asList(SENT_TO_WMS, CANCELLED));
        transitions.put(SENT_TO_WMS, 
            Arrays.asList(WMS_EXECUTING, FAILED));
        transitions.put(WMS_EXECUTING, 
            Arrays.asList(WMS_COMPLETED, FAILED));
        transitions.put(WMS_COMPLETED, 
            Arrays.asList(MES_CONFIRMED, FAILED));
        transitions.put(MES_CONFIRMED, 
            Arrays.asList(COMPLETED));
    }
    
    // 状态转换
    public boolean changeStatus(WMSTask task, 
                               WMSTaskStatus newStatus) {
        WMSTaskStatus current = task.getStatus();
        
        // 1. 校验转换是否合法
        if (!isValidTransition(current, newStatus)) {
            log.error("非法转换: {} -> {}", current, newStatus);
            return false;
        }
        
        // 2. 执行前置动作
        executeBeforeAction(task, newStatus);
        
        // 3. 更新状态
        task.setStatus(newStatus);
        taskMapper.updateById(task);
        
        // 4. 执行后置动作
        executeAfterAction(task, newStatus);
        
        return true;
    }
    
    // 前置动作
    private void executeBeforeAction(WMSTask task, 
                                     WMSTaskStatus newStatus) {
        switch (newStatus) {
            case SENT_TO_WMS:
                generateWMSDoc(task);  // 生成WMS单据
                break;
            case MES_CONFIRMED:
                validateTaskData(task);  // 校验数据
                break;
        }
    }
    
    // 后置动作
    private void executeAfterAction(WMSTask task, 
                                    WMSTaskStatus newStatus) {
        switch (newStatus) {
            case WMS_COMPLETED:
                updateMESInventory(task);  // 更新库存
                break;
            case COMPLETED:
                notifyERP(task);  // 通知ERP
                break;
            case FAILED:
                sendAlert(task);  // 发送告警
                break;
        }
    }
}
```

#### 异常恢复机制

```java
// 定时任务:恢复卡住的任务
@Scheduled(cron = "0 */5 * * * ?")  // 每5分钟
public void recoverFailedTasks() {
    // 1. 查询卡住的任务(超30分钟未更新)
    List<WMSTask> stuck = taskMapper.selectList(
        new QueryWrapper<WMSTask>()
            .in("status", SENT_TO_WMS, WMS_EXECUTING)
            .lt("update_time", 
                DateUtils.addMinutes(new Date(), -30))
    );
    
    for (WMSTask task : stuck) {
        // 2. 查询WMS实际状态
        String wmsStatus = queryWMSStatus(task.getWmsTaskNo());
        
        // 3. 同步状态
        if ("COMPLETED".equals(wmsStatus)) {
            changeStatus(task, WMS_COMPLETED);
        } else if ("FAILED".equals(wmsStatus)) {
            changeStatus(task, FAILED);
        }
    }
}
```

### 4.4 先进先出加权算法(算法应用)

这是**仓储管理的亮点**。

#### 评分因子

```java
// 先进先出评分
public class FIFOScoring {
    
    // 计算综合得分
    public double calculateScore(Inventory inv, int need) {
        double score = 0;
        
        // 1. 入库时间(50%权重)
        score += calculateTimeScore(inv) * 0.5;
        
        // 2. 保质期(30%权重)
        score += calculateShelfLifeScore(inv) * 0.3;
        
        // 3. 库位距离(10%权重)
        score += calculateDistanceScore(inv) * 0.1;
        
        // 4. 批次完整性(10%权重)
        score += calculateIntegrityScore(inv, need) * 0.1;
        
        return score;
    }
    
    // 入库时间得分
    private double calculateTimeScore(Inventory inv) {
        long days = getDaysSinceInbound(inv);
        // 入库越久,得分越高
        return Math.min(days / 30.0 * 100, 100);
    }
    
    // 保质期得分
    private double calculateShelfLifeScore(Inventory inv) {
        double ratio = getShelfLifeRatio(inv);
        // 剩余保质期越少,得分越高
        return (1 - ratio) * 100;
    }
    
    // 库位距离得分
    private double calculateDistanceScore(Inventory inv) {
        double distance = getDistance(inv.getLocation());
        // 距离越近,得分越高
        return (1 - distance/MAX_DISTANCE) * 100;
    }
    
    // 批次完整性得分
    private double calculateIntegrityScore(Inventory inv, int need) {
        if (inv.getQty() >= need) {
            return 100;  // 数量足够,满分
        } else {
            return (double)inv.getQty() / need * 100;
        }
    }
}
```

#### 使用示例

```java
// 卷绕上料推荐
public List<String> recommendCoils(String machineNo, String type) {
    // 1. 查询可用卷料
    List<Inventory> coils = getAvailableCoils(type);
    
    // 2. 计算得分
    FIFOScoring scorer = new FIFOScoring();
    for (Inventory coil : coils) {
        double score = scorer.calculateScore(coil, 1);
        coil.setScore(score);
    }
    
    // 3. 按得分降序
    coils.sort((a,b) -> 
        Double.compare(b.getScore(), a.getScore()));
    
    // 4. 取前3个推荐
    return coils.stream()
        .limit(3)
        .map(Inventory::getCoilCode)
        .collect(Collectors.toList());
}
```

---

## 第五章：面试要点总结

### 5.1 项目介绍话术(1分钟版)

```
面试官您好,我介绍一下衢州鹏辉电池MES项目。

这是个锂电池生产线的MES系统,客户做动力电池,
原来手工记录,质量追溯困难。
国家要求电池行业全程追溯,所以上MES系统。

我主要负责三块:

第一块是PACK段测试工具,通过串口连内阻仪采集数据。
难点是车间干扰大,串口丢数据。
我设计了动态重试策略,把成功率从70%提到98%。

第二块是仓储管理接口,跟U9 ERP对接,
处理采购订单、发料、退料。
还做了立库对接,用状态机管理入库出库流程,
实现了异常恢复机制。

第三块是生产工序流程,涉及配料、涂布、卷绕、化成这些。
重点做了批次管控,用图结构存储追溯链,
查询用递归算法,秒级响应。
还有先进先出,设计了加权评分算法。

效果是批次追溯从几小时缩短到几分钟,
库存准确率从85%提到99%。

大概就这些。
```

### 5.2 技术亮点总结(面试重点)

#### 亮点1: 设备通信容错机制

```
问题: 车间环境干扰大,串口丢数据
方案: 动态重试策略
     - 根据成功率自动调整延迟时间
     - 成功率低增加延迟,成功率高减少延迟
     - 最多重试5次,每次间隔可变
效果: 成功率从70%提到98%
```

#### 亮点2: 批次追溯图算法

```
问题: 一批浆料用多批原料,一批极片用多批浆料
     简单一对多不适合
方案: 多对多图结构
     - 用图节点存储批次关系
     - DFS深度优先遍历
     - 正向追溯和反向追溯
效果: 秒级查询,支持复杂关联
```

#### 亮点3: 立库对接状态机

```
问题: 立库是异步流程,状态复杂
方案: 状态机模式
     - 定义允许的状态转换
     - 转换前后执行动作
     - 定时任务恢复卡住的任务
效果: 异常自动恢复,数据不丢
```

#### 亮点4: 先进先出加权算法

```
问题: 简单按时间,不够灵活
方案: 加权评分算法
     - 入库时间50%
     - 保质期30%
     - 库位距离10%
     - 批次完整性10%
效果: 减少80%人工判断
```

### 5.3 常见面试问题

#### Q1: MES和ERP的区别?

```
ERP: 企业资源计划,管钱管人
     订单、采购、销售、财务、成本

MES: 制造执行系统,管生产
     工序、设备、质量、追溯、库存

关系: ERP下达生产订单给MES
     MES回传完工数据给ERP
```

#### Q2: 批次管控为什么复杂?

```
1. 工序多,容易跨批
   - 配料做100kg,用不完剩20kg
   - 下一批又用了这20kg
   
2. 不同工序策略不同
   - 配料:不允许跨批(配方影响质量)
   - 涂布:允许跨批(浆料不能浪费)
   - 卷绕:允许跨批(极片有报废)
   
3. 追溯链复杂
   - 一批浆料用多批原料
   - 一批极片用多批浆料
   - 形成多对多图结构
```

#### Q3: 立库对接难点在哪?

```
1. 异步流程
   MES下发任务→WMS执行→回传结果
   中间可能网络断、WMS故障
   
2. 状态同步
   MES和WMS状态可能不一致
   需要定时任务对账
   
3. 数据完整性
   入库、出库、移库
   任何一步失败都要回滚
```

#### Q4: 串口通信为什么不稳定?

```
1. 车间环境问题
   - 大电机、变频器电磁干扰
   - 温度高、湿度大
   - 线缆老化接触不良
   
2. 通信协议简单
   - 串口无校验机制
   - 数据可能乱码、丢失
   
3. 解决方案
   - 加CRC校验
   - 动态重试
   - 范围校验
   - 异常数据处理
```

#### Q5: 先进先出为什么要加权?

```
简单按时间有问题:
- 入库早但保质期长的,不急
- 入库晚但快过期的,要优先

加权综合考虑:
- 时间:入库越久优先级越高
- 保质期:剩余越少优先级越高
- 距离:库位越近优先级越高
- 完整性:数量足够优先级越高

更灵活,更符合实际需求
```

### 5.4 面试准备清单

**必须掌握**:

- [ ] MES系统定位和作用
- [ ] 电池生产工艺流程
- [ ] MES与ERP对接流程
- [ ] MES与立库对接流程
- [ ] 批次管控策略
- [ ] 先进先出算法
- [ ] 卷绕工序流程

**技术亮点**:

- [ ] 设备通信容错机制
- [ ] 批次追溯图算法
- [ ] 立库对接状态机
- [ ] 先进先出加权算法

**准备话术**:

- [ ] 1分钟项目介绍
- [ ] 3分钟详细讲解
- [ ] 技术难点和解决方案
- [ ] 项目效果和收获

