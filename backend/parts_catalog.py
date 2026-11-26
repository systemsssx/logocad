"""Library of 18 parametric, richly commented, append-safe industrial CAD components."""

from __future__ import annotations

from typing import Dict, List


INDUSTRIAL_PARTS: List[Dict[str, str]] = [
    # ==================== 1. 紧固连接 (4款) ====================
    {
        "id": "part_hex_flange_nut",
        "category": "紧固连接",
        "name": "国标六角法兰螺母",
        "summary": "带防松大垫肩与中心内孔，可调对边宽与法兰径",
        "params": "对边宽 13mm · 法兰 Ø17.9mm · 总高 8mm",
        "source": """// 【工业部件】国标六角法兰螺母 (可修改下方参数)
SAVE
  CLEAR
  VAR nut_s = 13.0        // 六角对边宽 (M8默认13mm; M6改10; M10改16)
  VAR nut_flange_d = 17.9 // 底部防松法兰直径
  VAR nut_flange_h = 2.0  // 法兰垫肩厚度
  VAR nut_hex_h = 6.0     // 六角主体高度
  VAR nut_bore_d = 6.8    // 中心螺纹底孔径 (M8底孔6.8; M6改5.0)

  // 1. 底部防松法兰盘 (先 2D FILL 再用 ERASE 挖孔，零 3D 布尔)
  CIRCLE nut_flange_d FILL
  CIRCLE nut_bore_d ERASE
  BODY
    UP nut_flange_h
  DONE

  // 2. 上层六角主体
  CLEAR
  HEX nut_s FILL
  CIRCLE nut_bore_d ERASE
  BODY
    UP nut_hex_h
  DONE
  CHAMFER 0.4 TOP
  CLEAR
END""",
    },
    {
        "id": "part_cbore_boss",
        "category": "紧固连接",
        "name": "内六角沉头螺丝安装座",
        "summary": "带国标 M4 沉头孔的精密圆台固定座，自动适配厚度",
        "params": "座径 Ø14mm · 高度 10mm · 规格 M4",
        "source": """// 【工业部件】内六角沉头螺丝安装座 (M4标准沉孔)
SAVE
  CLEAR
  VAR boss_d = 14.0       // 安装凸台外径 (mm)
  VAR boss_h = 10.0       // 凸台总高度 (mm)

  // 1. 生成实心安装凸台
  CIRCLE boss_d FILL
  BODY
    UP boss_h
  DONE
  CHAMFER 0.6 TOP

  // 2. 在当前顶面原点一键打穿国标 M4 沉头螺丝孔 (可改 "M3" / "M5" / "M6")
  CBORE "M4" THROUGH
  CLEAR
END""",
    },
    {
        "id": "part_hex_standoff",
        "category": "紧固连接",
        "name": "PCB 六角隔离铜柱",
        "summary": "外六角支撑体 + 顶部外螺柱 + 底部内螺纹孔",
        "params": "对边 6mm · 柱高 15mm · M3 螺柱",
        "source": """// 【工业部件】PCB 六角隔离铜柱 (阴阳螺柱)
SAVE
  CLEAR
  VAR st_s = 6.0          // 六角对边宽 (mm)
  VAR st_body_h = 15.0    // 六角支撑高度 (mm)
  VAR st_stud_d = 3.0     // 顶部 M3 外螺柱公称直径
  VAR st_stud_h = 6.0     // 顶部螺柱长度 (mm)
  VAR st_hole_d = 2.5     // 底部 M3 底孔直径

  // 1. 主体六角柱
  HEX st_s FILL
  BODY
    UP st_body_h
  DONE

  // 2. 顶部 M3 公头螺柱（带简化螺纹特征）
  THREAD st_stud_d 0.5 st_stud_h

  // 3. 退回底面，向上钻出底部内螺纹盲孔
  DOWN st_body_h
  PITCH 180
  DRILL st_hole_d 7.5 tip=118
  CLEAR
END""",
    },
    {
        "id": "part_angle_gusset",
        "category": "紧固连接",
        "name": "90° 双腰孔加强筋角码",
        "summary": "L 型工业连接角码，含调节腰型孔与三角加强筋",
        "params": "边长 32×32mm · 板厚 4mm · 腰孔宽 5.5mm",
        "source": """// 【工业部件】90° 双腰孔带加强筋连接角码
SAVE
  CLEAR
  VAR ag_len = 32.0       // 角码单边长度 (mm)
  VAR ag_w = 24.0         // 角码宽度 (mm)
  VAR ag_t = 4.0          // 板材厚度 (mm)
  VAR ag_slot_w = 5.5     // 安装调节腰型槽宽 (适配M5螺丝)

  // 1. 存入基准拐角锚点，先建水平底板与腰型调节孔
  SET "ag_corner"
  RECT ag_w ag_len r=3 FILL
  AT2D 0 4
    SLOT 12 ag_slot_w ERASE
  END
  BODY
    UP ag_t
  DONE

  // 2. 退回基准锚点立起 90° 竖直立板 (带腰型孔)
  RESET "ag_corner"
  BACK (ag_len / 2 - ag_t / 2)
  UP (ag_len / 2)
  PITCH -90
  CLEAR
  RECT ag_w ag_len r=3 FILL
  AT2D 0 -4
    SLOT 12 ag_slot_w ERASE
  END
  BODY
    UP ag_t
  DONE

  // 3. 回到内角位置，放置三角加强筋 (WEDGE 沿 +X 逐渐缩减，需旋转对齐 Y 方向)
  RESET "ag_corner"
  UP ag_t
  BACK (ag_len / 2 - ag_t)
  ROTATE Z 90
  RIGHT (ag_len * 0.32)
  WEDGE (ag_len * 0.65) 4.0 (ag_len * 0.65)
  CLEAR
END""",
    },
    # ==================== 2. 轴系传动 (4款) ====================
    {
        "id": "part_spur_gear_spoked",
        "category": "轴系传动",
        "name": "轮辐减重孔平键直齿轮",
        "summary": "标准 20° 压力角渐开线齿轮 + 平键轴孔 + 5 减重孔",
        "params": "模数 2.0 · 22齿 · 齿宽 10mm · 轴孔 Ø12",
        "source": """// 【工业部件】带轮辐孔平键标准直齿轮 (渐开线齿廓)
SAVE
  CLEAR
  VAR sg_m = 2.0          // 齿轮模数 m (mm)
  VAR sg_z = 22           // 齿数 z
  VAR sg_w = 10.0         // 齿宽厚度 (mm)
  VAR sg_bore = 12.0      // 中心轴孔直径 (mm)

  // 1. 2D 阶段一次合成：齿轮外轮廓 + 平键槽轴孔 + 5 个圆周减重孔
  GEAR2D sg_m sg_z FILL
  KEY_HOLE sg_bore 4.0 1.8 ERASE

  VAR sg_spoke_r = (sg_m * sg_z) * 0.30
  REPEAT 5 AS i
    VAR ang = i * 72
    AT2D (sg_spoke_r * cos(ang)) (sg_spoke_r * sin(ang))
      CIRCLE 6.5 ERASE
    END
  END

  // 2. 直接拉伸成型
  BODY
    UP sg_w
  DONE
  CLEAR
END""",
    },
    {
        "id": "part_helical_d_gear",
        "category": "轴系传动",
        "name": "D型扁轴孔螺旋斜齿轮",
        "summary": "连续自旋扭转斜齿轮，适配电机 D 型扁位轴直插",
        "params": "模数 1.5 · 20齿 · 螺旋扭转 18° · Ø8 D孔",
        "source": """// 【工业部件】D型轴孔螺旋斜齿轮 (自动平滑插值)
SAVE
  CLEAR
  VAR hg_m = 1.5          // 模数 (mm)
  VAR hg_z = 20           // 齿数
  VAR hg_h = 14.0         // 齿宽 (mm)
  VAR hg_twist = 18.0     // 端面螺旋扭转角 (度)

  GEAR2D hg_m hg_z FILL
  D_SHAFT 8.0 6.8 ERASE   // Ø8 电机轴，扁位保留厚度 6.8mm

  BODY
    UP hg_h
    TWIST hg_twist
  DONE
  CLEAR
END""",
    },
    {
        "id": "part_timing_pulley",
        "category": "轴系传动",
        "name": "双挡边同步带轮",
        "summary": "上下防脱挡边 + 中部带槽 + 轮毂顶丝锁紧孔",
        "params": "槽径 Ø28mm · 挡边 Ø34mm · Ø8轴孔 · M4顶丝",
        "source": """// 【工业部件】双挡边同步带轮 (含侧面顶丝锁紧孔)
SAVE
  CLEAR
  VAR tp_od = 34.0        // 防脱挡边外径 (mm)
  VAR tp_pitch_d = 28.0   // 皮带槽工作直径 (mm)
  VAR tp_bore = 8.0       // 中心轴孔径 (mm)
  VAR tp_belt_w = 10.0    // 皮带槽有效宽度 (mm)

  // 1. 下挡边
  CIRCLE tp_od FILL
  CIRCLE tp_bore ERASE
  BODY
    UP 1.8
  DONE

  // 2. 中部皮带轮槽身
  CLEAR
  CIRCLE tp_pitch_d FILL
  CIRCLE tp_bore ERASE
  BODY
    UP tp_belt_w
  DONE

  // 3. 上挡边 + 锁紧凸台轮毂
  CLEAR
  CIRCLE tp_od FILL
  CIRCLE tp_bore ERASE
  BODY
    UP 1.8
  DONE

  CLEAR
  CIRCLE 18.0 FILL
  CIRCLE tp_bore ERASE
  BODY
    UP 7.0
  DONE

  // 4. 在顶部轮毂侧面打 Ø3.3mm 顶丝底孔 (M4攻丝用)
  DOWN 3.5
  PITCH 90
  DRILL 3.3 10
  CLEAR
END""",
    },
    {
        "id": "part_clamp_coupling",
        "category": "轴系传动",
        "name": "开口夹紧式刚性联轴器",
        "summary": "上下轴套带切缝开口 + 侧面 M3 锁紧螺栓通孔",
        "params": "外径 Ø22mm · 高 28mm · Ø8中心孔",
        "source": """// 【工业部件】开口夹紧式联轴器主体
SAVE
  CLEAR
  VAR cp_od = 22.0        // 联轴器外径 (mm)
  VAR cp_id = 8.0         // 中心光轴孔径 (mm)
  VAR cp_h = 28.0         // 总长度 (mm)

  // 1. 先车削外圆筒带中心孔并倒内外端面角 (C0.5)
  CIRCLE cp_od FILL
  CIRCLE cp_id ERASE
  BODY
    UP cp_h
  DONE
  CHAMFER 0.5 TOP
  CHAMFER 0.5 BOTTOM

  // 2. 在 3D 阶段铣出单侧径向 1.6mm 弹性夹紧切缝 (SAVE 保护游标留在顶部)
  SAVE
    CUT
      DOWN cp_h
      RIGHT 7
      BOX 12 1.6 cp_h
    END
  END

  // 3. 侧向锁紧螺栓过孔 (上下各一处)
  DOWN 6
  PITCH 90
  RIGHT 7.5
  DRILL 3.2 THROUGH

  GO 16
  DRILL 3.2 THROUGH
  CLEAR
END""",
    },
    # ==================== 3. 支座机架 (4款) ====================
    {
        "id": "part_flange_bearing_seat",
        "category": "支座机架",
        "name": "6孔圆形阶梯法兰轴承座",
        "summary": "6颗M4沉头固定孔 + 止口凸台 + 侧面锁紧销孔",
        "params": "法兰 Ø72mm · 轴承孔 Ø24mm · 高 36mm",
        "source": """// 【工业部件】圆形6孔阶梯法兰轴承座 (含M4沉头孔)
SAVE
  CLEAR
  VAR fb_flange_d = 72.0  // 法兰底盘外径 (mm)
  VAR fb_bore_d = 24.0    // 轴承内孔径 (mm)
  VAR fb_pcd_r = 27.0     // 螺丝分布圆半径 (PCD Ø54)

  // 1. 底盘法兰
  CIRCLE fb_flange_d FILL
  CIRCLE fb_bore_d ERASE
  BODY
    UP 10
  DONE
  SET "fb_base"

  // 2. 6 个国标 M4 沉头安装孔
  REPEAT 6 AS i
    RESET "fb_base"
    ROTATE Z (i * 60)
    GO fb_pcd_r
    CBORE "M4" THROUGH
  END

  // 3. 轴承定位凸台与顶边倒圆角
  RESET "fb_base"
  CLEAR
  CIRCLE 44 FILL
  CIRCLE fb_bore_d ERASE
  BODY
    UP 26
  DONE
  FILLET 1.5 TOP

  // 4. 凸台侧面顶丝销孔
  RESET "fb_base"
  UP 14
  PITCH 90
  DRILL 6 16 tip=118
  CLEAR
END""",
    },
    {
        "id": "part_ucp_pillow_block",
        "category": "支座机架",
        "name": "UCP 立式双腰孔带座轴承架",
        "summary": "卧式安装底座 + 竖直轴承座环形立柱 + 中心过孔",
        "params": "底长 96mm · 轴心高 32mm · 轴孔 Ø20mm",
        "source": """// 【工业部件】UCP 立式带座轴承架
SAVE
  CLEAR
  VAR ucp_base_l = 96.0   // 底板总长 (mm)
  VAR ucp_base_w = 28.0   // 底板宽度 (mm)
  VAR ucp_center_h = 32.0 // 轴心距底面安装高度 (mm)
  VAR ucp_bore = 20.0     // 轴承配合孔径 (mm)

  // 1. 卧式底座与两侧长腰调节孔
  RECT ucp_base_l ucp_base_w r=4 FILL
  AT2D -35 0
    SLOT 12 6.5 ERASE
  END
  AT2D 35 0
    SLOT 12 6.5 ERASE
  END
  BODY
    UP 10
  DONE

  // 2. 升至轴心高度，立起游标沿 Y 向前后拉伸出竖直轴承环座
  UP (ucp_center_h - 10)
  PITCH 90
  BACK (ucp_base_w / 2)
  CLEAR
  CIRCLE 42 FILL
  CIRCLE ucp_bore ERASE
  BODY
    UP ucp_base_w
  DONE
  CLEAR
END""",
    },
    {
        "id": "part_nema17_bracket",
        "category": "支座机架",
        "name": "42步进电机 (NEMA17) L型安装架",
        "summary": "标准 31mm 孔距 + Ø22mm 止口孔 + 底座4长腰槽",
        "params": "面板 48×48mm · 止口 Ø22mm · 孔距 31×31mm",
        "source": """// 【工业部件】NEMA17 (42步进电机) L型安装支架
SAVE
  CLEAR
  VAR nm_w = 48.0         // 支架宽度 (mm)
  VAR nm_t = 4.0          // 钢板厚度 (mm)
  VAR nm_pitch = 31.0     // 42电机标准螺孔间距 31mm

  // 1. 底板及安装腰孔
  RECT nm_w 46 r=3 FILL
  AT2D -15 0
    SLOT 14 4.5 ERASE
  END
  AT2D 15 0
    SLOT 14 4.5 ERASE
  END
  BODY
    UP nm_t
  DONE

  // 2. 立起电机安装立面 (中心高 26mm)
  DOWN nm_t
  BACK (23 - nm_t / 2)
  UP nm_t
  PITCH -90
  GO 24
  CLEAR
  RECT nm_w 48 r=3 FILL
  CIRCLE 22.2 ERASE       // 电机定位止口孔
  AT2D (-nm_pitch / 2) (-nm_pitch / 2)
    CIRCLE 3.4 ERASE
  END
  AT2D (nm_pitch / 2) (-nm_pitch / 2)
    CIRCLE 3.4 ERASE
  END
  AT2D (nm_pitch / 2) (nm_pitch / 2)
    CIRCLE 3.4 ERASE
  END
  AT2D (-nm_pitch / 2) (nm_pitch / 2)
    CIRCLE 3.4 ERASE
  END
  BODY
    UP nm_t
  DONE
  CLEAR
END""",
    },
    {
        "id": "part_sk_shaft_support",
        "category": "支座机架",
        "name": "SK 立式光轴开口夹紧支座",
        "summary": "竖直抱箍立座 + 顶部弹性切缝 + 夹紧螺丝孔",
        "params": "底宽 48mm · 轴心高 26mm · 光轴 Ø12mm",
        "source": """// 【工业部件】SK12 立式光轴开口夹紧支座
SAVE
  CLEAR
  VAR sk_shaft = 12.0     // 夹持光轴直径 (mm)
  VAR sk_center_h = 26.0  // 轴心中心高度 (mm)
  VAR sk_depth = 14.0     // 支座前后厚度 (mm)

  // 1. 底座安装板与两侧 M5 固定孔
  RECT 48 sk_depth r=2 FILL
  AT2D -17 0
    CIRCLE 5.5 ERASE
  END
  AT2D 17 0
    CIRCLE 5.5 ERASE
  END
  BODY
    UP 6
  DONE

  // 2. 上部抱箍立柱（预先在 2D 阶段留出顶部夹紧开缝）
  DOWN 6
  PITCH 90
  BACK (sk_depth / 2)
  GO sk_center_h
  CLEAR
  RECT 26 32 r=4 FILL
  CIRCLE sk_shaft ERASE
  AT2D 0 11
    RECT 2.0 16 ERASE     // 顶部开口夹紧缝
  END
  BODY
    UP sk_depth
  DONE
  CLEAR
END""",
    },
    # ==================== 4. 流体管路 (3款) ====================
    {
        "id": "part_pipe_flange_rf",
        "category": "流体管路",
        "name": "国标 RF 突面平焊管道法兰",
        "summary": "标准螺栓环孔 + RF密封突台面 + 焊颈倒角",
        "params": "外径 Ø95mm · 管径 Ø32mm · 4-Ø11 孔",
        "source": """// 【工业部件】国标 RF 突面平焊管道法兰
SAVE
  CLEAR
  VAR pf_od = 95.0        // 法兰外径 (mm)
  VAR pf_id = 32.0        // 管道内通径 (mm)
  VAR pf_pcd = 70.0       // 螺栓分布圆直径 (mm)

  // 1. 主体法兰盘 + 4 颗螺栓孔
  CIRCLE pf_od FILL
  CIRCLE pf_id ERASE
  REPEAT 4 AS i
    VAR a = i * 90 + 45
    AT2D (pf_pcd / 2 * cos(a)) (pf_pcd / 2 * sin(a))
      CIRCLE 11.0 ERASE
    END
  END
  BODY
    UP 12
  DONE

  // 2. RF 突面密封台阶 (高 2mm)
  CLEAR
  CIRCLE 54.0 FILL
  CIRCLE pf_id ERASE
  BODY
    UP 2.0
  DONE
  CHAMFER 0.5 TOP
  CLEAR
END""",
    },
    {
        "id": "part_square_to_round_duct",
        "category": "流体管路",
        "name": "天圆地方薄壁变径风道接头",
        "summary": "底部圆角矩形平稳 NURBS 过渡到顶部圆口再加厚成壳",
        "params": "下口 60×40mm · 上口 Ø36mm · 壁厚 2.0mm",
        "source": """// 【工业部件】天圆地方薄壁变径风道接头 (NURBS 平滑变截面)
SAVE
  CLEAR
  VAR sqr_w = 60.0        // 底部方口宽 (mm)
  VAR sqr_d = 40.0        // 底部方口深 (mm)
  VAR sqr_r = 36.0        // 顶部圆口直径 (mm)
  VAR sqr_h = 38.0        // 过渡高度 (mm)

  // 1. 底部圆角矩形轮廓 (不写 FILL，保留纯线框生成光滑变截面薄风道曲面！)
  RECT sqr_w sqr_d r=6
  BODY
    UP sqr_h
    CLEAR
    CIRCLE sqr_r
  DONE

  // 2. 将无顶底盖的薄风道曲面直接加厚成 2mm 实心壁厚接头
  THICKEN 2.0
  CLEAR
END""",
    },
    {
        "id": "part_angled_tee_manifold",
        "category": "流体管路",
        "name": "45° 斜三通分叉管接头",
        "summary": "主立管与 45° 斜支管交汇，含中心贯通流道",
        "params": "主管 Ø26/Ø16 · 支管 Ø22/Ø12 · 斜角 45°",
        "source": """// 【工业部件】45° 斜三通分叉管接头
SAVE
  CLEAR
  VAR tee_main_od = 26.0  // 主管外径 (mm)
  VAR tee_main_id = 16.0  // 主管内径 (mm)
  VAR tee_br_od = 22.0    // 支管外径 (mm)
  VAR tee_br_id = 12.0    // 支管内径 (mm)

  // 1. 竖直主管外实心柱
  SET "tee_origin"
  CIRCLE tee_main_od FILL
  BODY
    UP 46
  DONE

  // 2. 从主管中段 18mm 处旋转 45° 长出斜向支管外柱
  RESET "tee_origin"
  UP 18
  PITCH 45
  SET "tee_branch"
  CLEAR
  CIRCLE tee_br_od FILL
  BODY
    UP 30
  DONE

  // 3. 分别钻通主管流道与斜支管流道，汇合于三通交点
  RESET "tee_origin"
  UP 46.1
  DRILL tee_main_id 46.2

  RESET "tee_branch"
  UP 30.1
  DRILL tee_br_id 34.0
  CLEAR
END""",
    },
    # ==================== 5. 机壳型材 (3款) ====================
    {
        "id": "part_enclosure_box",
        "category": "机壳型材",
        "name": "圆角抽壳仪器盒底座",
        "summary": "R8圆角壳体抽壳 + 内部4颗PCB固定铜柱螺孔",
        "params": "外形 100×70×28mm · 壁厚 2.4mm · M3 柱",
        "source": """// 【工业部件】圆角抽壳电子仪器外壳底座 (含4颗PCB定位柱)
SAVE
  CLEAR
  VAR box_w = 100.0       // 盒子外宽 (mm)
  VAR box_d = 70.0        // 盒子外深 (mm)
  VAR box_h = 28.0        // 盒子高度 (mm)
  VAR box_wall = 2.4      // 壳体壁厚 (mm)

  // 1. 生成圆角实心体并从顶部开口抽壳 (底面外圆角R4.5 > 壁厚2.4mm)
  RECT box_w box_d r=8 FILL
  BODY
    UP box_h
  DONE
  FILLET 4.5 BOTTOM
  SHELL box_wall TOP

  // 2. 退回内底面，在四角长出 4 颗带孔 PCB 定位柱
  DOWN (box_h - box_wall)
  SET "inner_floor"
  REPEAT 2 AS ix
    REPEAT 2 AS iy
      RESET "inner_floor"
      RIGHT (ix * 80 - 40)
      GO (iy * 50 - 25)
      CLEAR
      CIRCLE 7.5 FILL
      CIRCLE 2.6 ERASE    // M3 自攻螺丝底孔
      BODY
        UP 10
      DONE
    END
  END
  CLEAR
END""",
    },
    {
        "id": "part_vent_fan_panel",
        "category": "机壳型材",
        "name": "阵列散热通风风扇面板",
        "summary": "2D 降维一次挖空 5×5 散热栅格槽与四角螺丝孔",
        "params": "面板 80×80mm · 板厚 3mm · 栅格阵列",
        "source": """// 【工业部件】阵列散热通风面板 (纯2D FILL+ERASE 降维挖空)
SAVE
  CLEAR
  VAR fp_size = 80.0      // 面板边长 (mm)
  VAR fp_t = 3.0          // 面板厚度 (mm)

  RECT fp_size fp_size r=6 FILL

  // 四角安装孔 (标准 71.5mm 风扇孔距)
  REPEAT 2 AS ix
    REPEAT 2 AS iy
      AT2D (ix * 71.5 - 35.75) (iy * 71.5 - 35.75)
        CIRCLE 4.5 ERASE
      END
    END
  END

  // 中央阵列通风长槽 (2D 阶段直接挖空，编译极快)
  REPEAT 7 AS row
    VAR y_pos = (row - 3) * 8.0
    VAR slot_len = 52.0 - abs(row - 3) * 7.0
    AT2D 0 y_pos
      SLOT slot_len 4.2 ERASE
    END
  END

  BODY
    UP fp_t
  DONE
  CHAMFER 0.4 TOP
  CLEAR
END""",
    },
    {
        "id": "part_2020_extrusion",
        "category": "机壳型材",
        "name": "2020 欧标四向 T 槽工业铝型材",
        "summary": "标准 20×20mm 截面，四向 6mm T型槽与 Ø5 中心孔",
        "params": "截面 20×20mm · 槽宽 6.2mm · 长度 80mm",
        "source": """// 【工业部件】2020 欧标四向 T 槽铝型材段
SAVE
  CLEAR
  VAR al_size = 20.0      // 型材外方尺寸 (mm)
  VAR al_len = 80.0       // 铝型材长度 (mm)

  // 1. 20x20 R1.5 方基体 + 中心 Ø5.0mm M6攻丝孔
  RECT al_size al_size r=1.5 FILL
  CIRCLE 5.0 ERASE

  // 2. 四向 T 型槽挖空 (每面转 90° 复用同一槽形尺寸)
  REPEAT 4 AS i
    VAR ang = i * 90
    VAR ux = cos(ang)
    VAR uy = sin(ang)
    // 槽口缩颈 (宽6.2 深2.2)
    AT2D (ux * 8.9) (uy * 8.9)
      IF (i % 2) == 0
        RECT 2.6 6.2 ERASE
      ELSE
        RECT 6.2 2.6 ERASE
      END
    END
    // 内部 T 型螺母容纳腔 (宽11.2 深3.0)
    AT2D (ux * 6.8) (uy * 6.8)
      IF (i % 2) == 0
        RECT 2.8 11.2 ERASE
      ELSE
        RECT 11.2 2.8 ERASE
      END
    END
  END

  // 3. 沿 Z 轴拉出铝型材标准段
  BODY
    UP al_len
  DONE
  CLEAR
END""",
    },
]
