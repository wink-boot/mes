# MES系统对接流程图详解

> **专题**: 系统对接流程深度解析  
> **重要性**: ⭐⭐⭐⭐⭐ (面试必考)

---

## 目录

1. [MES与立库对接流程](#mes与立库对接流程)
2. [MES与ERP对接流程](#mes与erp对接流程)
3. [PACK段自动绑盘流程](#pack段自动绑盘流程)
4. [卷绕工序处理流程](#卷绕工序处理流程)
5. [批次管控流程](#批次管控流程)

---

## MES与立库对接流程

### 流程1: 立库入库完整流程

```
┌─────────────────────────────────────────────────────────┐
│                    立库入库流程                          │
└─────────────────────────────────────────────────────────┘

①立库入口扫码
      │
      ↓
②是否存在物料基础资料?
      ├─ NO → 向MES申请
      │       searchItemForWMS.action
      │       (返回物料信息)
      │
      └─ YES ↓
      
③收料上架校验
  向MES申请校验
  getInfoByCodeForWMS.action
      ├─ NO → 线下动作(人工处理)
      │
      └─ YES ↓
      
④保存托盘信息
  向MES申请保存
  saveTableInfoForWMS.action
      │
      ↓
⑤等待IQC质检结果
      ├─ NO → 立库动作(隔离区)
      │
      └─ YES ↓
      
⑥入库上架前校验
  向MES查询库位
  getInfoForQueryByCodeForWMS.action
      ├─ NO → 线下动作
      │
      └─ YES ↓
      
⑦保存入库记录
  向MES保存入库
  inboundTableInfoForWMS.action
      │
      ↓
⑧立库自动上架到指定库位
      │
      ↓
⑨入库完成
```

### 流程2: 生产领料流程

```
┌─────────────────────────────────────────────────────────┐
│                生产领料流程(立库拣货)                     │
└─────────────────────────────────────────────────────────┘

【前置条件】
MES生产领料单 ← 车间发起领料申请
      │
      ↓
      
①立库获取拣货任务
  向MES申请任务
  getProduceIssueInfoForWMS.action
      ├─ NO → 线下动作(人工领料)
      │
      └─ YES ↓
      │
      └─ 返回:领料单号、物料清单、数量、库位
      
②立库调度拣货
  • WMS规划拣货路径
  • 堆垛机自动取货
  • 送到出库口
      │
      ↓
      
③保存每个波次拣货数据
  向MES保存拣货记录
  saveProduceIssueInfoForWMS.action
      ├─ NO → 立库扣减库存(WMS内部)
      │
      └─ YES ↓
      
④审核完成发料
  向MES申请完成发料
  sendProduceIssueInfoToU9ForWMS.action
      ├─ NO → MES关闭U9领料单
      │       同步扣减MES库存
      │
      └─ YES ↓
      
⑤领料完成
  • U9领料单关闭
  • MES库存扣减
  • WMS库存扣减
```

### 关键接口说明

| 接口名称 | 调用时机 | 请求参数 | 返回数据 |
|---------|---------|---------|---------|
| **searchItemForWMS** | 扫码物料不存在时 | 物料编码 | 物料名称、规格、单位 |
| **getInfoByCodeForWMS** | 收料上架前 | 托盘条码 | 校验结果、物料信息 |
| **saveTableInfoForWMS** | 校验通过后 | 托盘信息 | 保存成功/失败 |
| **getInfoForQueryByCodeForWMS** | IQC合格后 | 托盘条码 | 可用库位列表 |
| **inboundTableInfoForWMS** | 确定库位后 | 托盘+库位 | 入库单号 |
| **getProduceIssueInfoForWMS** | 立库获取任务 | 无(自动拉取) | 领料单列表 |
| **saveProduceIssueInfoForWMS** | 拣货完成 | 拣货明细 | 保存成功/失败 |
| **sendProduceIssueInfoToU9ForWMS** | 审核发料 | 领料单号 | 处理结果 |

### 接口调用示例

```java
/**
 * 立库入库接口调用示例
 */
public class WMSInboundExample {
    
    // 1. 查询物料基础信息
    public JSONObject searchItem(String materialCode) {
        String url = API_URL + "/searchItemForWMS.action";
        JSONObject request = new JSONObject();
        request.put("materialCode", materialCode);
        
        JSONObject response = HttpUtil.post(url, request);
        /*
        返回:
        {
          "success": true,
          "data": {
            "materialCode": "10115000009",
            "materialName": "PVDF",
            "spec": "工业级",
            "unit": "KG"
          }
        }
        */
        return response;
    }
    
    // 2. 校验托盘条码
    public JSONObject validatePallet(String palletCode) {
        String url = API_URL + "/getInfoByCodeForWMS.action";
        JSONObject request = new JSONObject();
        request.put("palletCode", palletCode);
        
        JSONObject response = HttpUtil.post(url, request);
        /*
        返回:
        {
          "success": true,
          "data": {
            "palletCode": "202109080002",
            "materialCode": "10115000009",
            "materialName": "PVDF",
            "qty": 2000,
            "unit": "KG",
            "supplierBatch": "2021-09-08",
            "productDate": "2021-09-08"
          }
        }
        */
        return response;
    }
    
    // 3. 保存托盘信息
    public JSONObject savePallet(String palletCode, String location) {
        String url = API_URL + "/saveTableInfoForWMS.action";
        JSONObject request = new JSONObject();
        request.put("palletCode", palletCode);
        request.put("locationCode", location);
        request.put("status", "待质检");
        
        JSONObject response = HttpUtil.post(url, request);
        /*
        返回:
        {
          "success": true,
          "data": {
            "tableId": "T202310010001",
            "message": "保存成功"
          }
        }
        */
        return response;
    }
    
    // 4. 查询可用库位
    public JSONObject queryLocation(String palletCode) {
        String url = API_URL + "/getInfoForQueryByCodeForWMS.action";
        JSONObject request = new JSONObject();
        request.put("palletCode", palletCode);
        
        JSONObject response = HttpUtil.post(url, request);
        /*
        返回:
        {
          "success": true,
          "data": {
            "recommendLocations": [
              {"locationCode": "A-01-01-01", "distance": 10},
              {"locationCode": "A-01-01-02", "distance": 12},
              {"locationCode": "A-01-02-01", "distance": 15}
            ]
          }
        }
        */
        return response;
    }
    
    // 5. 保存入库记录
    public JSONObject saveInbound(String palletCode, String location) {
        String url = API_URL + "/inboundTableInfoForWMS.action";
        JSONObject request = new JSONObject();
        request.put("palletCode", palletCode);
        request.put("locationCode", location);
        request.put("inboundTime", new Date());
        
        JSONObject response = HttpUtil.post(url, request);
        /*
        返回:
        {
          "success": true,
          "data": {
            "inboundNo": "IN202310010001",
            "message": "入库成功,等待立库上架"
          }
        }
        */
        return response;
    }
}
```

---

## MES与ERP对接流程

### 流程1: 下仓流程(半成品入库)

```
┌─────────────────────────────────────────────────────────┐
│            半成品/成品下仓流程(MES→U9)                    │
└─────────────────────────────────────────────────────────┘

①包装车间实物入半成品仓库
      │
      ↓
②包装选择半成品工单
  (在MES系统中选择)
      │
      ↓
③打包卡板
  • 将产品装箱
  • 多箱装一个卡板
  • 贴卡板标签
      │
      ↓
④MES完工入库
  选择半成品工单,标准完工
  • 输入完工数量
  • 选择仓库
      │
      ↓
⑤扫码卡板号
  • PDA扫描卡板条码
  • 自动关联完工数量
      │
      ↓
⑥MES自动报送U9
  调用U9 WebService接口
  • 完工报告单号
  • 生产订单号
  • 完工数量
  • 仓库、库位
      │
      ↓
⑦U9仓库接收
  自动生成入库单
      │
      ↓
⑧U9单据自动审核完成
  • 库存增加
  • 生产订单完工数量更新
```

### 流程2: 成品下仓流程

```
┌─────────────────────────────────────────────────────────┐
│              成品下仓流程(两阶段)                         │
└─────────────────────────────────────────────────────────┘

【阶段1:半成品工单下仓】
U9系统单独走半成品工单下仓
(与上面流程相同)
      │
      ↓
      
【阶段2:成品工单下仓】      
①开成品工单领半成品电芯料
  • 辅材
  • 物料齐套
      │
      ↓
②MES完工入库选择成品工单
  标准完工
      │
      ↓
③扫码卡板号
      │
      ↓
④MES自动报送U9
      │
      ↓
⑤U9仓库接收,自动审核
      │
      ↓
⑥扫出货单发货
```

### 流程3: 半成品返工流程

```
┌─────────────────────────────────────────────────────────┐
│          半成品返工流程(整卡不解盘)                       │
└─────────────────────────────────────────────────────────┘

①仓库半成品返工
  整卡不解盘模式
      │
      ↓
②返工工单领料出库
  • U9生成返工工单
  • MES接收返工工单
      │
      ↓
③返工完成
  (具体工序省略)
      │
      ↓
④MES完工入库选择返工完工报告
      │
      ↓
⑤扫码卡板号
      │
      ↓
⑥MES自动报送U9
      │
      ↓
⑦U9仓库接收,自动审核
```

### U9接口调用说明

```java
/**
 * U9 ERP接口调用示例
 */
public class U9InterfaceExample {
    
    // 1. 完工入库报送U9
    public String reportProductionReceipt(String moNo, 
                                         String palletNo, 
                                         int qty) {
        // 构造U9请求
        JSONObject request = new JSONObject();
        request.put("EntCode", "001");        // 企业编码
        request.put("OrgCode", "002");        // 组织编码
        request.put("UserCode", "admin");     // 用户编码
        request.put("OptType", "ProductionReceipt");  // 操作类型
        
        JSONObject data = new JSONObject();
        data.put("MO", moNo);                 // 生产订单号
        data.put("Qty", qty);                 // 完工数量
        data.put("Warehouse", "半成品仓");    // 仓库
        data.put("Location", "A-01-01");      // 库位
        data.put("PalletNo", palletNo);       // 卡板号
        data.put("DocDate", new Date());      // 单据日期
        
        request.put("Data", data);
        
        // 调用U9 WebService
        String response = callU9WebService(
            "MES_ProductionReceipt",  // 服务名
            request
        );
        
        /*
        U9返回:
        {
          "Success": true,
          "DocNo": "RK202310010001",  // U9入库单号
          "Message": "入库成功"
        }
        */
        return response;
    }
    
    // 2. 发料单报送U9
    public String reportMaterialIssue(String issueNo) {
        JSONObject request = new JSONObject();
        request.put("EntCode", "001");
        request.put("OrgCode", "002");
        request.put("UserCode", "admin");
        request.put("OptType", "IssueQry");  // 发料查询
        
        JSONArray docNos = new JSONArray();
        docNos.add(issueNo);
        request.put("listDocNo", docNos);
        
        String response = callU9WebService(
            "MES_MaterialIssue",
            request
        );
        
        return response;
    }
    
    // 3. 退料单报送U9
    public String reportMaterialReturn(String returnNo) {
        JSONObject request = new JSONObject();
        request.put("EntCode", "001");
        request.put("OptType", "ReturnQry");  // 退料查询
        
        JSONArray docNos = new JSONArray();
        docNos.add(returnNo);
        request.put("listDocNo", docNos);
        
        String response = callU9WebService(
            "MES_MaterialReturn",
            request
        );
        
        return response;
    }
}
```

---

## PACK段自动绑盘流程

### 完整流程图

```
┌─────────────────────────────────────────────────────────┐
│             分选机自动绑盘流程(时序图)                    │
└─────────────────────────────────────────────────────────┘

【时序1】MES预制箱唛号码(按班次)
         • 早班:BOX001-BOX100
         • 中班:BOX101-BOX200
         • 晚班:BOX201-BOX300
              │
              ↓
              
【时序2】栏位底层放置箱唛时
         员工操作:
         ①先放卡板到栏位底层
         ②扫码底层箱唛号
         ③与栏位绑定
         
         示例:
         栏位A-A1 ← 绑定 → 卡板PALLET001
              │
              ↓
              
【时序3】员工入料(泡沫棉+箱子)
         扫码箱唛号与层级标号绑定
         
         【泡沫棉出入料记忆板】
         ┌────────────────┐
         │ 层级  箱唛  操作 │
         ├────────────────┤
         │ 5层  BOX9 [删除]│
         │ 4层  BOX8 [删除]│
         │ 3层  BOX7 [删除]│
         │ 2层  BOX6 [删除]│
         │ 1层  BOX5 [删除]│
         └────────────────┘
              │
              ↓
              
【时序4】机械手自动取泡沫棉时
         根据入料记忆获取箱唛号
         • 机器知道:取第3层 = 取BOX7
         • 机器知道:这个箱子应该装A品电芯
              │
              ↓
              
【时序5】设备每次抓取5PCS电芯时
         都向MES上报:
         • 档位(A/B/C品)
         • 栏位(A-A1/A-A2...)
         • 箱唛号(BOX7)
         • 5个电芯条码
         
         MES校验:
         ①箱唛号是否合法
         ②档位是否匹配(A品箱不能装B品)
         ③电芯是否重复
              │
              ↓
              
【时序6】每个箱唛装满时(50颗)
         报送MES做关箱动作
         MES整体逻辑校验:
         ①箱内电芯数量=50
         ②箱内电芯档位一致
         ③箱内电芯无重复
         ④箱内电芯质量合格
              │
              ↓
              
【时序7】整个栈板装完时(4箱)
         一次性报送MES:
         • 栏位信息
         • 栈板条码
         • 所有箱唛号(4个)
         • 所有电芯条码(200个)
         
         MES整体校验:
         ①栈板装箱数量=4
         ②所有箱子已关箱
         ③所有箱子档位一致(不能混档)
         
         MES自动打印栈板标签:
         • 栈板条码
         • 产品型号
         • 档位
         • 数量
         • 生产日期
              │
              ↓
              
【时序8】OQC质检策略
         抽检任务:
         ①抽检箱唛与电芯实物一致性
           扫箱唛BOX7→随机抽3颗电芯→扫码对比
         
         ②抽检电芯档位是否混装
           箱子标A品→检查是否有B品电芯
         
         ③抽检箱唛档位是否混装
           栈板上→检查是否有不同档位的箱
```

### 关键业务规则

| 规则 | 说明 | 异常处理 |
|------|------|---------|
| **箱唛预制** | 每班次预制固定数量箱唛号 | 不够时系统自动生成 |
| **栏位绑定** | 先放卡板再绑定,防止放错 | 绑定错误允许解绑 |
| **入料记忆** | 人工入料时记录层级和箱号 | 取走需删除记忆(防呆) |
| **档位匹配** | A品箱只能装A品电芯 | 档位不符设备报警 |
| **关箱校验** | 装满50颗才能关箱 | 数量不足不允许关箱 |
| **关盘校验** | 装满4箱才能关盘 | 箱数不足不允许关盘 |
| **不允许混档** | 同一栈板只能一个档位 | 混档设备报警 |

### 设备与MES交互代码示例

```java
/**
 * 分选机自动绑盘接口
 */
public class SortingMachineBinding {
    
    // 1. 绑定栏位和卡板
    public JSONObject bindLocationPallet(String location, 
                                        String palletNo) {
        JSONObject request = new JSONObject();
        request.put("location", location);      // A-A1
        request.put("palletNo", palletNo);      // PALLET001
        request.put("bindTime", new Date());
        
        return mesService.call("bindLocationPallet", request);
    }
    
    // 2. 入料记忆(记录层级和箱号)
    public JSONObject recordBoxLayer(int layer, String boxNo) {
        JSONObject request = new JSONObject();
        request.put("layer", layer);      // 3(第3层)
        request.put("boxNo", boxNo);      // BOX7
        request.put("operator", "张三");
        
        return mesService.call("recordBoxLayer", request);
    }
    
    // 3. 抓取电芯时上报
    public JSONObject reportCellPick(String location, 
                                    String boxNo,
                                    String grade,
                                    List<String> cellCodes) {
        JSONObject request = new JSONObject();
        request.put("location", location);   // A-A1
        request.put("boxNo", boxNo);         // BOX7
        request.put("grade", grade);         // A品
        request.put("cellCodes", cellCodes); // 5个电芯条码
        
        /*
        MES校验:
        1. 箱唛号是否合法
        2. 档位是否匹配
        3. 电芯是否重复
        4. 电芯是否合格
        */
        
        return mesService.call("validateAndSaveCells", request);
    }
    
    // 4. 关箱
    public JSONObject closeBox(String boxNo) {
        JSONObject request = new JSONObject();
        request.put("boxNo", boxNo);
        
        /*
        MES校验:
        1. 箱内电芯数量=50
        2. 箱内电芯档位一致
        3. 箱内电芯无重复
        */
        
        return mesService.call("closeBox", request);
    }
    
    // 5. 关盘
    public JSONObject closePallet(String location, 
                                 String palletNo,
                                 List<String> boxNos) {
        JSONObject request = new JSONObject();
        request.put("location", location);
        request.put("palletNo", palletNo);
        request.put("boxNos", boxNos);  // 4个箱唛号
        
        /*
        MES校验:
        1. 栈板装箱数量=4
        2. 所有箱子已关箱
        3. 所有箱子档位一致
        
        MES动作:
        自动打印栈板标签
        */
        
        return mesService.call("closePallet", request);
    }
}
```

---

## 卷绕工序处理流程

### 完整业务流程

```
┌─────────────────────────────────────────────────────────┐
│               卷绕接口处理逻辑(详细版)                    │
└─────────────────────────────────────────────────────────┘

开始
  │
  ↓
①采集DC数据(设备上传)
  数据包含:
  • 设备编号
  • 正极片条码
  • 负极片条码
  • 隔膜条码
  • 卷芯条码
  • 工艺参数
  │
  ↓
  校验:序列异常、数据缺失?
  ├─ YES → SHUTDOWN(停机)
  │        • 记录异常日志
  │        • 发送告警
  └─ NO ↓
  
②获取工单(按模式)
  查询线体配置
  ├─ 非混线模式 → 取设备上绑定的MO
  └─ 混线模式 → 
       ① 查询正极片父MO
       ② 校验正极片与机台是否同线别
          ├─ 同线别 → 使用正极片MO
          └─ 不同线别 → 使用设备MO
  │
  ↓
  
③扫码不良校验
  查询极片/隔膜是否NG
  ├─ 是NG → SHUTDOWN
  │         • 提示:该极片已判定不良
  │         • 建议:更换极片
  └─ 正常 ↓
  
④获取上料批次
  查询上一个卷芯的上料批次
  覆写DC表(用于批次追溯)
  │
  ↓
  
⑤产品参数管控
  校验:OCV、内阻、厚度等
  ├─ 不合格 → PICK(挑出)
  │           • 打不良标记
  │           • 流入不良品仓
  └─ 合格 ↓
  
⑥重码校验
  查询卷芯条码是否已存在
  ├─ 重复 → PICK
  │         • 提示:条码重复
  │         • 建议:重新打码
  └─ 正常 ↓
  
⑦OH数据校验
  校验设备数据完整性
  ├─ 异常 → SHUTDOWN
  │         • 缺少关键数据
  │         • 数据格式错误
  └─ 正常 ↓
  
⑧创建流程
  创建SFC(Shop Floor Control)
  ├─ 工单异常 → SHUTDOWN
  │            • 工单已关闭
  │            • 工单数量已满
  └─ 正常 ↓
  
⑨短路自动打marking
  如果检测到短路
  → 自动标记MK(不良品标记)
  │
  ↓
  
⑩扣料
  消耗极片/隔膜库存
  ├─ 库存不足 → SHUTDOWN
  │            • 提示:库存不足
  │            • 建议:补充库存
  └─ 正常 ↓
  
⑪产品参数管控(二次校验)
  再次校验产品参数
  ├─ 不合格 → 覆写DC_RESULT
  │           执行PICK
  └─ 合格 ↓
  
⑫总结果判定
  综合所有检测结果
  ├─ 不良 → 不良品登记
  │         • 记录不良原因
  │         • 记录不良代码
  │         • 流入不良品仓
  └─ 良品 ↓
  
⑬过站
  完成工序,记录:
  • 过站时间
  • 操作员
  • 设备
  • 工艺参数
  │
  ↓
  
⑭统计正常投入数量
  更新MO完工数量
  │
  ↓
结束
```

### 混线模式工单获取详细逻辑

```
┌─────────────────────────────────────────────────────────┐
│              卷绕工单获取逻辑(混线模式)                   │
└─────────────────────────────────────────────────────────┘

扫码正极片
  │
  ↓
查询正极片的父MO(生产订单)
  SELECT mo_no FROM t_coil 
  WHERE coil_code = '正极片条码'
  │
  ↓ 返回:MO-2023100001
  
校验正极片与机台是否同线别?
  ① 查询机台所属线别
     SELECT line_code FROM t_machine 
     WHERE machine_no = '卷绕机编号'
     返回:LINE-A
     
  ② 查询MO所属线别
     SELECT line_code FROM t_mo 
     WHERE mo_no = 'MO-2023100001'
     返回:LINE-A
     
  ③ 比较线别
     LINE-A == LINE-A ? 
     │
     ├─ 是(同线别) → 
     │    使用正极片MO
     │    return "MO-2023100001"
     │    
     └─ 否(不同线别) →
          取设备上绑定的工单
          SELECT mo_no FROM t_machine_mo 
          WHERE machine_no = '卷绕机编号'
          return "MO-2023100002"
```

### 代码实现示例

```java
/**
 * 卷绕接口处理
 */
public class WindingProcess {
    
    /**
     * 处理卷绕数据
     */
    public JSONObject processWinding(JSONObject dcData) {
        try {
            // 1. 采集DC数据校验
            if (!validateDCData(dcData)) {
                return shutdown("DC数据异常");
            }
            
            // 2. 获取工单
            String machineNo = dcData.optString("machineNo");
            String anodeCoil = dcData.optString("anodeCoil");
            String moNo = getWindingMO(machineNo, anodeCoil);
            
            // 3. 扫码不良校验
            if (isNG(anodeCoil) || isNG(dcData.optString("cathodeCoil"))) {
                return shutdown("极片已判定不良");
            }
            
            // 4. 获取上料批次
            String lastBatch = getLastWindingBatch(machineNo);
            dcData.put("batch", lastBatch);
            
            // 5. 产品参数管控
            if (!validateParameters(dcData)) {
                return pick("产品参数不合格");
            }
            
            // 6. 重码校验
            String coreCode = dcData.optString("coreCode");
            if (isDuplicate(coreCode)) {
                return pick("卷芯条码重复");
            }
            
            // 7. OH数据校验
            if (!validateOHData(dcData)) {
                return shutdown("设备数据不完整");
            }
            
            // 8. 创建流程
            String sfcNo = createSFC(moNo, coreCode, dcData);
            if (sfcNo == null) {
                return shutdown("创建SFC失败,工单异常");
            }
            
            // 9. 短路自动打marking
            if (dcData.optBoolean("shortCircuit")) {
                markingMK(coreCode, "短路");
            }
            
            // 10. 扣料
            if (!consumeMaterial(moNo, dcData)) {
                return shutdown("库存不足");
            }
            
            // 11. 产品参数管控(二次)
            if (!validateParametersAgain(dcData)) {
                updateDCResult(coreCode, "NG");
                return pick("二次校验不合格");
            }
            
            // 12. 总结果判定
            if (dcData.optString("result").equals("NG")) {
                registerDefect(coreCode, dcData);
                return error("不良品");
            }
            
            // 13. 过站
            passStation(sfcNo, machineNo, dcData);
            
            // 14. 统计正常投入数量
            updateMOQty(moNo, 1);
            
            return success("卷绕成功");
            
        } catch (Exception e) {
            log.error("卷绕处理异常", e);
            return shutdown("系统异常:" + e.getMessage());
        }
    }
}
```

---

## 批次管控流程

### 全工序批次管控策略

```
┌─────────────────────────────────────────────────────────┐
│              批次管控设计(全工序)                         │
└─────────────────────────────────────────────────────────┘

配料段:
 • 制作浆料选择对应批次
 ├─ 风险:PMC排产多批次,操作员可能选错
 └─ 方案:系统推荐当前批次,非推荐需审批

配料段:
 • 分散釜/成品罐转储控制
 ├─ 风险:未控制先进先出,可能插队
 └─ 方案:先进先出管控,设置时间窗口

涂布段:
 • 是否允许跨批次使用浆料?
 ├─ 风险:浆料剩余,必然跨批
 └─ 方案:允许跨批,记录跨批信息,主管审批

辊压段:
 • 时间段内涂布卷先进先出
 ├─ 风险:极片保质期,需优先用旧的
 └─ 方案:先进先出窗口,可配时间差(如24h)

模切段:
 • 时间段内涂布卷先进先出
 └─ 方案:
    ① 先进先出窗口控制
    ② MK卷料除外
    ③ 模切产出卷料必须入库才能用

卷绕段:
 • 存在跨批
 ├─ 风险:极片报废/MK,必定跨批
 └─ 方案:
    ① 允许跨批
    ② 用正极片实际产出计量批次

盖板刻码:
 • 存在跨批
 ├─ 风险:设备刻码可能与PMC批次不一致
 └─ 方案:
    ① PMC下达MO时指定刻码批次
    ② 设备刻码数量达到MO数量则停止
    ③ 必须切换批次

烘烤/一次注液:
 • 系统支持允许/拦截批次
 └─ 方案:按线体/工序分别设置

化成库:
 • 库内批次混乱
 ├─ 风险:化成/OCV0不合格返库,混批
 └─ 方案:
    ① 明确是否包含返工批次
    ② 允许库内最多N个批次
    ③ 超出后拦截,不允许投放

二次注液/密封钉/氦检:
 • 系统支持允许/拦截批次
 └─ 方案:按线体/工序分别设置

分容库:
 • 库内批次混乱
 ├─ 风险:分容/OCV不合格返库
 └─ 方案:限制最多N个批次

包装扫码:
 • 严格批次校验
 └─ 方案:按线体/工序分别设置
```

### 配料-涂布批次管控详细设计

```
┌─────────────────────────────────────────────────────────┐
│           配料-涂布浆料批次管控(FDS-ITRJ-0010)            │
└─────────────────────────────────────────────────────────┘

【场景1】配料房制作浆料

①PMC下达3个批次:A、B、C
  所有批次都未关闭

②配料员进入配料界面
  系统自动推荐:批次A(按优先级)

③如果选择批次B(非推荐)
  ├─ 系统弹窗:
  │   "当前推荐批次A,确定选择批次B?"
  │   请输入原因:_________
  │   请上传现场照片:[上传]
  │   
  └─ 提交后,发送待办给班长审批
      ├─ 班长同意 → 允许生产批次B
      └─ 班长拒绝 → 必须生产批次A

【场景2】涂布机使用浆料

①涂布机当前生产批次A
  扫码浆料:SL-A-001(批次A)
  → 批次一致,允许上料

②涂布机当前生产批次A
  扫码浆料:SL-B-001(批次B)
  → 批次不一致,系统判断:
  
  查询系统配置:
  ├─ 配置[严格模式:不允许跨批]
  │   → 拦截:"当前批次A,浆料批次B,不允许跨批!"
  │   
  └─ 配置[允许模式:记录跨批]
      → 弹窗:
         "跨批使用,需记录跨批信息"
         新批次:批次B
         旧批次:批次A
         预计用量:20kg
         请工艺主管审批
         
      → 主管审批后,允许上料
      → 自动记录:
         • 跨批时间
         • 新旧批次
         • 使用比例
         • 审批人
      → 产出极片标记:"混批"

【场景3】极片追溯查询

①扫码极片:JIP-2023100001
  查询批次追溯:
  
  SELECT * FROM t_batch_trace
  WHERE child_batch = 'JIP-2023100001'
  
  返回:
  ┌──────────┬──────────┬────────┐
  │ 父批次    │ 子批次    │ 比例   │
  ├──────────┼──────────┼────────┤
  │ 浆料批次A │ 极片批次1 │ 80%   │
  │ 浆料批次B │ 极片批次1 │ 20%   │
  └──────────┴──────────┴────────┘
  
  继续追溯浆料:
  ┌──────────┬──────────┬────────┐
  │ 父批次    │ 子批次    │ 比例   │
  ├──────────┼──────────┼────────┤
  │ 正极材料A │ 浆料批次A │ 100%  │
  │ 正极材料B │ 浆料批次B │ 50%   │
  │ 正极材料C │ 浆料批次B │ 50%   │
  └──────────┴──────────┴────────┘
  
  最终追溯结果:
  该极片使用了3批原材料:
  • 正极材料A: 80%
  • 正极材料B: 10%
  • 正极材料C: 10%
```

---

**本文档详细讲解了MES系统所有重要对接流程,
建议结合实际操作和代码加深理解。**

**面试重点**: 
1. 立库对接流程(8步)
2. 下仓流程(U9对接)
3. 分选机自动绑盘(8个时序)
4. 卷绕工序处理(14步)
5. 批次管控策略(全工序)
