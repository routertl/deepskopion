-- rr unknown-llm (AI-generated)
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-------------------------------------------------------------------------------
-- Title      : tb_regbank_ro_ds_t3_54
-- Project    : deepskopion / DS-T3.54 EDGE_OVF_CNT_UART read-only proof
-------------------------------------------------------------------------------
-- The generated inner regbank (tich.system_regbank) alone. The FPGA side loads one slot, EDGE_OVF_CNT_UART
-- (0x012C), through REGS_IN with LOAD_VALID; every other REGS_IN slot is idle (valid = '0'). With LOAD_VALID low an
-- AXI write to 0x012C must leave the loaded value in place: in the core the slot is reloaded every clock
-- (valid = '1'), which would hide a writable slot, so read-only is proven here with the load idle.
-------------------------------------------------------------------------------
library ieee;
use ieee.std_logic_1164.all;
use ieee.numeric_std.all;

library tich;
use tich.system_regbank_pkg.all;

entity tb_regbank_ro_ds_t3_54 is
  port (
    CLK           : in  std_logic;
    RST           : in  std_logic;
    LOAD_DATA     : in  std_logic_vector(31 downto 0);
    LOAD_VALID    : in  std_logic;
    S_AXI_AWADDR  : in  std_logic_vector(9 downto 0);
    S_AXI_AWVALID : in  std_logic;
    S_AXI_AWREADY : out std_logic;
    S_AXI_WDATA   : in  std_logic_vector(31 downto 0);
    S_AXI_WSTRB   : in  std_logic_vector(3 downto 0);
    S_AXI_WVALID  : in  std_logic;
    S_AXI_WREADY  : out std_logic;
    S_AXI_BRESP   : out std_logic_vector(1 downto 0);
    S_AXI_BVALID  : out std_logic;
    S_AXI_BREADY  : in  std_logic;
    S_AXI_ARADDR  : in  std_logic_vector(9 downto 0);
    S_AXI_ARVALID : in  std_logic;
    S_AXI_ARREADY : out std_logic;
    S_AXI_RDATA   : out std_logic_vector(31 downto 0);
    S_AXI_RRESP   : out std_logic_vector(1 downto 0);
    S_AXI_RVALID  : out std_logic;
    S_AXI_RREADY  : in  std_logic
  );
end entity tb_regbank_ro_ds_t3_54;

architecture sim of tb_regbank_ro_ds_t3_54 is
  signal regsIn  : t_memArrayReg;
  signal regsOut : t_memArrayReg;
begin
  p_regs_in : process (LOAD_DATA, LOAD_VALID)
  begin
    for i in regsIn'range loop
      regsIn(i).data  <= (others => '0');
      regsIn(i).valid <= '0';
    end loop;
    regsIn(C_INDEX_EDGE_OVF_CNT_UART / 4).data  <= LOAD_DATA;
    regsIn(C_INDEX_EDGE_OVF_CNT_UART / 4).valid <= LOAD_VALID;
  end process p_regs_in;

  u_regbank : entity tich.system_regbank
    generic map (
      G_ADDR_WIDTH => 10,
      G_DATA_WIDTH => 32
    )
    port map (
      CLK           => CLK,
      RST           => RST,
      S_AXI_AWADDR  => S_AXI_AWADDR,
      S_AXI_AWPROT  => (others => '0'),
      S_AXI_AWVALID => S_AXI_AWVALID,
      S_AXI_AWREADY => S_AXI_AWREADY,
      S_AXI_WDATA   => S_AXI_WDATA,
      S_AXI_WSTRB   => S_AXI_WSTRB,
      S_AXI_WVALID  => S_AXI_WVALID,
      S_AXI_WREADY  => S_AXI_WREADY,
      S_AXI_BRESP   => S_AXI_BRESP,
      S_AXI_BVALID  => S_AXI_BVALID,
      S_AXI_BREADY  => S_AXI_BREADY,
      S_AXI_ARADDR  => S_AXI_ARADDR,
      S_AXI_ARPROT  => (others => '0'),
      S_AXI_ARVALID => S_AXI_ARVALID,
      S_AXI_ARREADY => S_AXI_ARREADY,
      S_AXI_RDATA   => S_AXI_RDATA,
      S_AXI_RRESP   => S_AXI_RRESP,
      S_AXI_RVALID  => S_AXI_RVALID,
      S_AXI_RREADY  => S_AXI_RREADY,
      REGS_IN       => regsIn,
      REGS_OUT      => regsOut
    );
end architecture sim;
