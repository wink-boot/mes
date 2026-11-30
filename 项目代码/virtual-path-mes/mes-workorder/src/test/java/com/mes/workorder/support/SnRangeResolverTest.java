package com.mes.workorder.support;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

/**
 * SN 区间展开规则测试。
 */
class SnRangeResolverTest {

    @Test
    @DisplayName("前缀+数字区间按序展开并保持补零宽度")
    void expandsZeroPaddedRange() {
        List<String> sns = SnRangeResolver.expand("SN0010010001", "SN0010010003", 10);
        assertEquals(List.of("SN0010010001", "SN0010010002", "SN0010010003"), sns);
    }

    @Test
    @DisplayName("起止倒置时自动纠正方向")
    void swapsReversedRange() {
        List<String> sns = SnRangeResolver.expand("A010", "A008", 10);
        assertEquals(List.of("A008", "A009", "A010"), sns);
    }

    @Test
    @DisplayName("展开数量受报工数量限制")
    void respectsReportQuantityLimit() {
        List<String> sns = SnRangeResolver.expand("SN0001", "SN0100", 5);
        assertEquals(5, sns.size());
        assertEquals("SN0001", sns.get(0));
        assertEquals("SN0005", sns.get(4));
    }

    @Test
    @DisplayName("超过上限时按 MAX_EXPAND 截断")
    void capsAtMaxExpand() {
        List<String> sns = SnRangeResolver.expand("S1", "S999999", 0);
        assertEquals(SnRangeResolver.MAX_EXPAND, sns.size());
    }

    @Test
    @DisplayName("前缀不同无法连续展开时退化为起止两条")
    void fallsBackForMismatchedPrefix() {
        List<String> sns = SnRangeResolver.expand("AB001", "CD002", 100);
        assertEquals(List.of("AB001", "CD002"), sns);
    }

    @Test
    @DisplayName("仅起始 SN 时只展开一个")
    void handlesSingleSn() {
        assertEquals(List.of("SN-ONLY"), SnRangeResolver.expand("SN-ONLY", null, 10));
        assertEquals(List.of("SN-ONLY"), SnRangeResolver.expand("SN-ONLY", "  ", 10));
    }

    @Test
    @DisplayName("空起始 SN 返回空列表")
    void handlesBlankStart() {
        assertTrue(SnRangeResolver.expand(null, "SN2", 10).isEmpty());
        assertTrue(SnRangeResolver.expand("  ", "SN2", 10).isEmpty());
    }

    @Test
    @DisplayName("countOf 解析区间数量")
    void countsRange() {
        assertEquals(100, SnRangeResolver.countOf("SN0001", "SN0100"));
        assertEquals(1, SnRangeResolver.countOf("SN0001", "XX0100"));
        assertEquals(0, SnRangeResolver.countOf(null, "SN0100"));
    }
}
