package com.mes.workorder.support;

import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * SN 区间展开工具。
 *
 * <p>支持两类写法：</p>
 * <ul>
 *   <li>前缀 + 纯数字序号：{@code SN0010010001 ~ SN0010010100} → 展开 100 个；</li>
 *   <li>无法解析为连续区间时：至少返回起止两个 SN（容错，不阻断报工）。</li>
 * </ul>
 *
 * <p>安全边界：单次展开上限 {@link #MAX_EXPAND}，防止误填区间把服务打挂；
 * 起止数量与报工数量不一致时以较小者为准。</p>
 *
 * @author MES
 */
public final class SnRangeResolver {

    /** 单次报工最多展开的 SN 数量 */
    public static final int MAX_EXPAND = 5000;

    private static final Pattern TRAILING_DIGITS = Pattern.compile("^(.*?)(\\d+)$");

    private SnRangeResolver() {
    }

    /**
     * 展开 SN 区间。
     *
     * @param snStart 起始 SN（含）
     * @param snEnd   结束 SN（含）
     * @param limit   期望数量上限（通常为报工数量），<=0 表示不限制（仍受 MAX_EXPAND 约束）
     * @return 展开后的 SN 列表，顺序与起始 SN 一致；无法解析时返回起止两个
     */
    public static List<String> expand(String snStart, String snEnd, int limit) {
        if (snStart == null || snStart.isBlank()) {
            return List.of();
        }
        String start = snStart.trim();
        if (snEnd == null || snEnd.isBlank()) {
            return List.of(start);
        }
        String end = snEnd.trim();

        Matcher ms = TRAILING_DIGITS.matcher(start);
        Matcher me = TRAILING_DIGITS.matcher(end);
        if (!ms.matches() || !me.matches()) {
            // 非「前缀+数字」结构，无法连续展开，退化为起止两条
            return start.equals(end) ? List.of(start) : List.of(start, end);
        }

        String prefixS = ms.group(1);
        String prefixE = me.group(1);
        String digitsS = ms.group(2);
        String digitsE = me.group(2);
        if (!prefixS.equals(prefixE)) {
            // 前缀不同，无法视为连续区间
            return start.equals(end) ? List.of(start) : List.of(start, end);
        }

        long from;
        long to;
        try {
            from = Long.parseLong(digitsS);
            to = Long.parseLong(digitsE);
        } catch (NumberFormatException e) {
            return start.equals(end) ? List.of(start) : List.of(start, end);
        }
        if (to < from) {
            long tmp = from;
            from = to;
            to = tmp;
        }

        long count = to - from + 1;
        int cap = MAX_EXPAND;
        if (limit > 0) {
            cap = Math.min(cap, limit);
        }
        if (count > cap) {
            count = cap;
            to = from + count - 1;
        }

        int width = Math.max(digitsS.length(), digitsE.length());
        List<String> sns = new ArrayList<>((int) count);
        for (long i = from; i <= to; i++) {
            sns.add(prefixS + String.format("%0" + width + "d", i));
        }
        return sns;
    }

    /**
     * 解析起止 SN 所代表的产出数量（无法解析区间时按 1 处理）。
     */
    public static int countOf(String snStart, String snEnd) {
        if (snStart == null || snStart.isBlank()) {
            return 0;
        }
        if (snEnd == null || snEnd.isBlank()) {
            return 1;
        }
        Matcher ms = TRAILING_DIGITS.matcher(snStart.trim());
        Matcher me = TRAILING_DIGITS.matcher(snEnd.trim());
        if (!ms.matches() || !me.matches() || !ms.group(1).equals(me.group(1))) {
            return 1;
        }
        try {
            long from = Long.parseLong(ms.group(2));
            long to = Long.parseLong(me.group(2));
            if (to < from) {
                long tmp = from;
                from = to;
                to = tmp;
            }
            return (int) Math.min(to - from + 1, Integer.MAX_VALUE);
        } catch (NumberFormatException e) {
            return 1;
        }
    }
}
