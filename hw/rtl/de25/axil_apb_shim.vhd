-- rr unknown-llm (AI-generated)
-------------------------------------------------------------------------------
-- File       : axil_apb_shim.vhd
-- Standard   : VHDL-2008
-- SPDX-FileCopyrightText: 2026 Daniel J. Mazure
-- SPDX-License-Identifier: CERN-OHL-W-2.0
-- Description: AXI4-Lite slave to APB3 master: AW and W are accepted independently and the APB setup phase starts
--              once both halves are present.
-- AXI4-Lite slave to APB3 master.  AW and W are accepted independently;
-- the APB setup phase cannot begin until both halves are present.
library ieee;
use ieee.std_logic_1164.all;

entity axil_apb_shim is
  port (
    CLK_I       : in std_logic;
    RST_I       : in std_logic;
    S_AWADDR_I  : in std_logic_vector(31 downto 0);
    S_AWVALID_I : in std_logic;
    S_AWREADY_O : out std_logic;
    S_WDATA_I   : in std_logic_vector(31 downto 0);
    S_WSTRB_I   : in std_logic_vector(3 downto 0);
    S_WVALID_I  : in std_logic;
    S_WREADY_O  : out std_logic;
    S_BRESP_O   : out std_logic_vector(1 downto 0);
    S_BVALID_O  : out std_logic;
    S_BREADY_I  : in std_logic;
    S_ARADDR_I  : in std_logic_vector(31 downto 0);
    S_ARVALID_I : in std_logic;
    S_ARREADY_O : out std_logic;
    S_RDATA_O   : out std_logic_vector(31 downto 0);
    S_RRESP_O   : out std_logic_vector(1 downto 0);
    S_RVALID_O  : out std_logic;
    S_RREADY_I  : in std_logic;
    PADDR_O     : out std_logic_vector(31 downto 0);
    PSEL_O      : out std_logic;
    PENABLE_O   : out std_logic;
    PWRITE_O    : out std_logic;
    PWDATA_O    : out std_logic_vector(31 downto 0);
    PRDATA_I    : in std_logic_vector(31 downto 0);
    PREADY_I    : in std_logic;
    PSLVERR_I   : in std_logic
  );
end entity axil_apb_shim;

architecture rtl of axil_apb_shim is
  type t_state is (IDLE, APB_SETUP, APB_ACCESS, AXI_WRITE_RESP, AXI_READ_RESP);
  signal state_r : t_state := IDLE;
  signal awHold_r, wHold_r : std_logic := '0';
  signal awaddr_r, araddr_r, wdata_r : std_logic_vector(31 downto 0) := (others => '0');
  signal rdata_r : std_logic_vector(31 downto 0) := (others => '0');
  signal write_r, error_r : std_logic := '0';
begin
  -- CTU APB3 has no byte-strobe input. Partial AXI writes are refused instead
  -- of silently widening them into a destructive full-word write.
  S_AWREADY_O <= '1' when state_r = IDLE and awHold_r = '0' else '0';
  S_WREADY_O  <= '1' when state_r = IDLE and wHold_r = '0' else '0';
  S_ARREADY_O <= '1' when state_r = IDLE and awHold_r = '0' and
                            wHold_r = '0' and S_AWVALID_I = '0' and
                            S_WVALID_I = '0' else '0';
  S_BVALID_O <= '1' when state_r = AXI_WRITE_RESP else '0';
  S_BRESP_O  <= "10" when error_r = '1' else "00";
  S_RVALID_O <= '1' when state_r = AXI_READ_RESP else '0';
  S_RRESP_O  <= "10" when error_r = '1' else "00";
  S_RDATA_O  <= rdata_r;

  PADDR_O   <= awaddr_r when write_r = '1' else araddr_r;
  PWDATA_O  <= wdata_r;
  PWRITE_O  <= write_r;
  PSEL_O    <= '1' when state_r = APB_SETUP or state_r = APB_ACCESS else '0';
  PENABLE_O <= '1' when state_r = APB_ACCESS else '0';

  pr_apb_shim : process(CLK_I)
  begin
    if rising_edge(CLK_I) then
      if RST_I = '1' then
        state_r <= IDLE; awHold_r <= '0'; wHold_r <= '0'; error_r <= '0';
      else
        case state_r is
          when IDLE =>
            if S_AWVALID_I = '1' and awHold_r = '0' then
              awaddr_r <= S_AWADDR_I; awHold_r <= '1';
            end if;
            if S_WVALID_I = '1' and wHold_r = '0' then
              wdata_r <= S_WDATA_I; wHold_r <= '1';
              if S_WSTRB_I /= "1111" then error_r <= '1'; end if;
            end if;
            if awHold_r = '1' and wHold_r = '1' then
              write_r <= '1'; awHold_r <= '0'; wHold_r <= '0';
              if error_r = '1' then state_r <= AXI_WRITE_RESP;
              else state_r <= APB_SETUP; end if;
            elsif S_ARVALID_I = '1' and S_ARREADY_O = '1' then
              araddr_r <= S_ARADDR_I; write_r <= '0'; state_r <= APB_SETUP;
            end if;
          when APB_SETUP => state_r <= APB_ACCESS;
          when APB_ACCESS =>
            if PREADY_I = '1' then
              error_r <= PSLVERR_I;
              if write_r = '1' then state_r <= AXI_WRITE_RESP;
              else rdata_r <= PRDATA_I; state_r <= AXI_READ_RESP; end if;
            end if;
          when AXI_WRITE_RESP =>
            if S_BREADY_I = '1' then state_r <= IDLE; error_r <= '0'; end if;
          when AXI_READ_RESP =>
            if S_RREADY_I = '1' then state_r <= IDLE; error_r <= '0'; end if;
        end case;
      end if;
    end if;
  end process pr_apb_shim;
end architecture rtl;
