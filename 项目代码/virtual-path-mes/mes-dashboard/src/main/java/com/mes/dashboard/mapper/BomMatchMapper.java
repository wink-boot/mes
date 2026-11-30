package com.mes.dashboard.mapper;

import org.apache.ibatis.annotations.Mapper;
import org.apache.ibatis.annotations.Param;
import org.apache.ibatis.annotations.Select;

/**
 * 工单产品 → BOM 匹配查询。
 *
 * <p>工单只记录产品名称/型号，BOM 通过成品物料（material）关联，
 * 这里按「物料名称 + 规格型号」优先匹配，再退回 BOM 名称模糊匹配。</p>
 *
 * @author MES
 */
@Mapper
public interface BomMatchMapper {

    /**
     * 按产品名称/型号匹配可用 BOM（已发布/已验证优先）。
     *
     * @param productName  产品名称
     * @param productModel 产品型号（可为空）
     * @return BOM ID，无匹配返回 null
     */
    @Select("""
            <script>
            SELECT b.id
            FROM bom b
            LEFT JOIN material m ON m.id = b.product_id AND m.deleted = 0
            WHERE b.deleted = 0
              AND (b.status IS NULL OR b.status &lt;&gt; 'DRAFT')
              AND (
                    (m.material_name = #{productName}
                     <if test="productModel != null and productModel != ''">
                       AND (m.spec = #{productModel} OR m.spec IS NULL OR m.spec = '')
                     </if>)
                 OR b.bom_name = #{productName}
                 OR b.bom_name = CONCAT(#{productName}, ' ', #{productModel})
              )
            ORDER BY CASE b.status
                        WHEN 'RELEASED' THEN 0
                        WHEN 'PUBLISHED' THEN 1
                        WHEN 'VALIDATED' THEN 2
                        ELSE 3
                     END,
                     b.id DESC
            LIMIT 1
            </script>
            """)
    Long matchBomId(@Param("productName") String productName,
                    @Param("productModel") String productModel);
}
