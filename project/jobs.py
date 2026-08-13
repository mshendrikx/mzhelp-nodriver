import os
import math
import time
import random
import base64
import requests
import asyncio

from dotenv import load_dotenv
from bs4 import BeautifulSoup
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from project.models import (
    Players,
    PlayersTraining,
    Countries,
    Transfers,
    Mzcontrol,
    Users,
    Bids,
)
from project.common import (
    get_db,
    only_numerics,
    countries_data,
    get_utc_string,
    process_training_data,
    utc_input,
    date_input,
)
from project.nodriver_helper import MZDriver, run_sync

from . import logger

load_dotenv()


def get_transfer_searches(countries):

    searches = []
    for country in countries:
        if country.ages > 18:
            age = 19
            while age <= country.ages:
                search = []
                search.append(str(country.id))
                search.append(str(age))
                search.append(str(age))
                age += 1
                searches.append(search)
            search = []
            search.append(str(country.id))
            search.append(str(age))
            search.append("37")
            searches.append(search)
        else:
            search = []
            search.append(str(country.id))
            search.append("19")
            search.append("37")
            searches.append(search)

    return searches


def job_nations():
    session = get_db()

    async def _async_nations():
        async with MZDriver(headless=True) as sb:
            await sb.open("https://www.managerzone.com/")
            await sb.click(
                'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
            )
            await sb.type('input[id="login_username"]', os.environ.get("MZUSER"))
            await sb.type('input[id="login_password"]', os.environ.get("MZPASS"))
            await sb.click('a[id="login"]')
            await sb.open("https://www.managerzone.com/?p=national_teams&type=senior")

            countries_sel_el = await sb.find_element("#cid")
            outer_html = (
                countries_sel_el.get_attribute("outerHTML")
                if countries_sel_el
                else ""
            )
            soup = BeautifulSoup(outer_html, "lxml")
            countries_sel = soup.find_all("option")

            for country_sel in countries_sel:
                country_id = int(country_sel.get("value"))
                await sb.select_option_by_value(
                    '//*[@id="cid"]', country_sel.get("value")
                )
                await sb.wait_for_element(
                    '//*[@id="ui-tabs-1"]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[1]/img'
                )
                country_db = session.query(Countries).filter_by(id=country_id).first()
                if country_db:
                    continue
                country = Countries()
                country.id = country_id
                country.name = country_sel.text
                flag_el = await sb.get(
                    '//*[@id="ui-tabs-1"]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[1]/img'
                )
                country.flag = flag_el.screenshot_as_base64 if flag_el else ""
                country.ages = 0
                session.add(country)
                session.commit()

    run_sync(_async_nations())


def job_control():

    session = get_db()
    control = session.query(Mzcontrol).first()
    if not control:
        return

    async def _async_control():
        async with MZDriver(headless=True) as sb:
            await sb.open("https://www.managerzone.com/")
            await sb.click(
                'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
            )
            await sb.type('input[id="login_username"]', os.environ.get("MZUSER"))
            await sb.type('input[id="login_password"]', os.environ.get("MZPASS"))
            await sb.click('a[id="login"]')
            try:
                text = await sb.get_text('//*[@id="header-stats-wrapper"]/h5[3]')
                season = int(only_numerics(text.split("·")[0]))
            except Exception as e:
                season = None
            if season != None:
                if control.season != season:
                    control.season = season
                    session.commit()
                    players = session.query(Players).all()
                    for player in players:
                        player.age = season - player.season
                    session.commit()

            if utc_input() > control.eventend:
                try:
                    await sb.wait_for_element('a[href="/?p=event"]')
                    event_el = await sb.get_element(
                        '//*[@id="mainDiv"]/div[2]/div/a/span/span'
                    )
                    event_date = (
                        event_el.text.split("End date: ")[1] if event_el else ""
                    )
                    control.eventend = date_input(
                        date=event_date, format="%b %d %Y, %H:%M"
                    )
                    session.commit()
                except Exception as e:
                    logger.warning("No running event")

            # Determine Countries
            await sb.open("https://www.managerzone.com/?p=national_teams&type=senior")
            cookies = await sb.get_cookies()
            rsession = requests.Session()
            for cookie in cookies:
                rsession.cookies.set(cookie["name"], cookie["value"])

            countries_sel_el = await sb.find_element("#cid")
            outer_html = (
                countries_sel_el.get_attribute("outerHTML")
                if countries_sel_el
                else ""
            )
            soup = BeautifulSoup(outer_html, "html.parser")
            countries_sel = soup.find_all("option")

            for country_sel in countries_sel:
                country_id = int(country_sel.get("value"))
                add_country = False
                country = session.query(Countries).filter_by(id=country_id).first()
                if country:
                    if (
                        country.code
                        and country.shield
                        and country.ages
                        and country.flag
                        and country.name
                    ):
                        continue
                else:
                    country = Countries()
                    country.id = country_id
                    add_country = True

                await sb.select_option_by_value(
                    '//*[@id="cid"]', country_sel.get("value")
                )
                await sb.wait_for_element(
                    '//*[@id="ui-tabs-1"]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[1]/img'
                )
                if not country.name:
                    country.name = country_sel.text

                if not country.flag:
                    flag_el = await sb.get(
                        '//*[@id="ui-tabs-1"]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[1]/img'
                    )
                    country.flag = flag_el.screenshot_as_base64 if flag_el else ""

                if not country.ages:
                    country.ages = 18

                if not country.code:
                    src_url = await sb.get_attribute(
                        '//*[@id="ui-tabs-1"]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[1]/img',
                        "src",
                    )
                    if src_url:
                        src_url = src_url.split("flags/s_")[1]
                        country.code = src_url.split(".")[0]

                if not country.shield:
                    img_url = (
                        "https://www.managerzone.com/nocache-952/img/flags/15/"
                        + (country.code or "")
                        + ".png"
                    )
                    response = rsession.get(img_url)
                    if response.status_code == 200:
                        country.shield = base64.b64encode(response.content).decode(
                            "utf-8"
                        )

                if add_country:
                    session.add(country)

                session.commit()

    run_sync(_async_control())


def job_transfers():

    count_transfer = 0

    session = get_db()

    countries = session.query(Countries).all()
    searches = []
    for country in countries:
        if country.ages > 18:
            age = 19
            while age <= country.ages:
                search = []
                search.append(str(country.id))
                search.append(str(age))
                search.append(str(age))
                age += 1
                searches.append(search)
            search = []
            search.append(str(country.id))
            search.append(str(age))
            search.append("37")
            searches.append(search)
        else:
            search = []
            search.append(str(country.id))
            search.append("19")
            search.append("37")
            searches.append(search)

    if len(searches) == 0:
        logger.warning("No searches to process")
        return

    logger.info(f"Start Nodriver")

    async def _async_transfers():
        nonlocal count_transfer
        async with MZDriver(headless=True) as sb:
            logger.info(f"Nodriver loaded")
            logger.info(f"Open ManagerZone")
            await sb.open("https://www.managerzone.com/")
            logger.info(f"Confirm cookies")
            await sb.click(
                'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
            )
            logger.info(f"Enter login data")
            await sb.type('input[id="login_username"]', os.environ.get("MZUSER"))
            await sb.type('input[id="login_password"]', os.environ.get("MZPASS"))
            logger.info(f"Click Login button")
            await sb.click('a[id="login"]')
            logger.info(f"Wait for start page load")
            await sb.wait_for_element('//*[@id="header-username"]')
            await sb.open("https://www.managerzone.com/?p=profile&sub=change")

            # Get Time Zone
            await sb.wait_for_element('//*[@id="profile"]/div[4]/div/select')
            time_zone = await sb.execute_script(
                """
                (function() {
                    var sel = document.querySelector('#profile select') || document.evaluate('//*[@id="profile"]/div[4]/div/select', document, null, XPathResult.FIRST_ORDERED_NODE_TYPE, null).singleNodeValue;
                    return sel ? sel.options[sel.selectedIndex].text : '';
                })()
                """
            )

            await sb.open("https://www.managerzone.com/?p=transfer")
            await sb.wait_for_element('//*[@id="players_container"]')
            utc_string = get_utc_string(format="%Y-%m-%d")

            pages_soup = []

            # update control table with deadline
            mzcontrol = session.query(Mzcontrol).first()
            deadline_control = mzcontrol.deadline
            utc_string = get_utc_string(format="%d/%m/%Y %I:%M%p")
            mzcontrol.deadline = date_input(utc_string, 1, "UTC")
            session.commit()

            logger.info("Start SOUP data")
            try:
                for search in searches:
                    await sb.click_xpath('//*[@id="resetb"]')
                    await sb.select_option_by_value('//*[@id="deadline"]', "3")
                    await sb.select_option_by_value(
                        '//*[@id="nationality"]', search[0]
                    )
                    await sb.type('input[id="agea"]', search[1])
                    await sb.type('input[id="ageb"]', search[2])
                    await sb.click_xpath('//*[@id="searchb"]')
                    next_link = True
                    count = 0
                    while next_link:
                        await asyncio.sleep(2)
                        count += 1
                        try:
                            await sb.wait_for_element(
                                '//*[@id="thePlayers_0"]', timeout=2
                            )
                            players_container = await sb.find_element(
                                "#players_container"
                            )
                            outer_html = (
                                players_container.get_attribute("outerHTML")
                                if players_container
                                else ""
                            )
                            soup = BeautifulSoup(outer_html, "lxml")
                            page_soup = []
                            page_soup.append(soup)
                            page_soup.append(int(search[0]))

                            pages_soup.append(page_soup)
                            has_next = await sb.execute_script(
                                """
                                (function() {
                                    var links = document.querySelectorAll('div.transferSearchPages a');
                                    for (var i = 0; i < links.length; i++) {
                                        if (links[i].innerText.includes('Next')) {
                                            links[i].click();
                                            return true;
                                        }
                                    }
                                    return false;
                                })()
                                """
                            )
                            if not has_next:
                                break
                        except Exception as e:
                            message = (
                                "Error in search: "
                                + str(search[0])
                                + " "
                                + str(search[1])
                                + " "
                                + str(search[2])
                                + " "
                                + str(count)
                            )
                            logger.error(message)
                            logger.error(e)
                            break

            except Exception as e:
                logger.error(e)

            logger.info("End SOUP data")

            utc_now = utc_input()

            session.query(Transfers).filter(
                Transfers.deadline < utc_now, Transfers.active == 1
            ).update({"active": 0})

            session.commit()

            logger.info("Start basic player data")
            player = None
            players = []
            reuse_players = []
            added_players = 0
            modified_players = 0
            for page_soup in pages_soup:
                players_soup = page_soup[0].find_all(class_="playerContainer")

                for player_soup in players_soup:
                    try:
                        header = player_soup.h2
                        player_id = 0
                        player_id = int(header.find(class_="player_id_span").text)
                        if player_id in players:
                            continue
                        player_name = header.find(class_="player_name").text
                        player = (
                            session.query(Players).filter_by(id=player_id).first()
                        )
                        if not player:
                            added_players += 1
                            message = (
                                "Add player: " + str(player_id) + " " + player_name
                            )
                            logger.info(message)
                            player = Players()
                            player.id = player_id
                            player.country = 0
                            player.teamid = 0
                            player.number = 0
                            player.retiring = 0
                            player.national = 0
                            add_player = True
                        else:
                            modified_players += 1
                            message = (
                                "Modify player: "
                                + str(player_id)
                                + " "
                                + player_name
                            )
                            logger.info(message)
                            add_player = False
                        player.changedat = utc_input()
                        player.country = page_soup[1]
                        player.name = player_name
                        if player_soup.find(class_="dg_playerview_retire"):
                            player.retiring = 1
                        float_left = player_soup.find(class_="floatLeft")
                        float_left = float_left.table.tbody
                        float_left = float_left.find_all("tr")
                        player_chars = float_left[0].find_all("tr")
                        player_skills = float_left[8].find_all("tr")
                        float_right = player_soup.find(
                            class_="floatRight transfer-control-area"
                        )
                        float_right = float_right.find_all(class_="box_dark")
                        player.traininginfo = 1
                        player.salary = 0
                        for player_char in player_chars:
                            if "Age" in player_char.text:
                                player.age = int(only_numerics(player_char.text))
                                player.transferage = player.age
                            elif "Foot" in player_char.text:
                                if "Left" in player_char.text:
                                    player.foot = 0
                                elif "Right" in player_char.text:
                                    player.foot = 1
                                else:
                                    player.foot = 2
                            elif "Height" in player_char.text:
                                player.height = int(only_numerics(player_char.text))
                            elif "Weight" in player_char.text:
                                player.weight = int(only_numerics(player_char.text))
                            elif "Born" in player_char.text:
                                player.season = int(only_numerics(player_char.text))
                            elif "Balls" in player_char.text:
                                player.totalskill = int(
                                    only_numerics(player_char.text)
                                )
                        money_info = float_right[0].find_all("span")
                        player.value = int(only_numerics(money_info[0].text))
                        player.salary = int(only_numerics(money_info[1].text))

                        try:
                            stars_data = player_skills[13]
                            stars_data = stars_data.find_all(
                                class_="scout_report_stars"
                            )
                            star_high = stars_data[0].find_all("i")
                            player.starhigh = int(len(star_high))
                            star_low = stars_data[1].find_all("i")
                            player.starlow = int(len(star_low))
                            star_trainning = stars_data[2].find_all("i")
                            player.startraining = int(len(star_trainning))
                            player.scoutinfo = 1
                        except:
                            player.starhigh = 0
                            player.starlow = 0
                            player.startraining = 0
                            player.scoutinfo = 0

                        player_skill = player_skills[0]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.speedscout = 1
                            else:
                                player.speedscout = 2
                        except:
                            player.speedscout = 0
                        player.speed = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )
                        if player_skill.find(class_="maxed"):
                            player.speedmax = 1
                        else:
                            player.speedmax = 0

                        player_skill = player_skills[1]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.staminascout = 1
                            else:
                                player.staminascout = 2
                        except:
                            player.staminascout = 0
                        player.stamina = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.staminamax = 1
                        else:
                            player.staminamax = 0

                        player_skill = player_skills[2]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.intelligencescout = 1
                            else:
                                player.intelligencescout = 2
                        except:
                            player.intelligencescout = 0
                        player.intelligence = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.intelligencemax = 1
                        else:
                            player.intelligencemax = 0

                        player_skill = player_skills[3]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.passingscout = 1
                            else:
                                player.passingscout = 2
                        except:
                            player.passingscout = 0
                        player.passing = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.passingmax = 1
                        else:
                            player.passingmax = 0

                        player_skill = player_skills[4]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.shootingscout = 1
                            else:
                                player.shootingscout = 2
                        except:
                            player.shootingscout = 0
                        player.shooting = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.shootingmax = 1
                        else:
                            player.shootingmax = 0

                        player_skill = player_skills[5]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.headingscout = 1
                            else:
                                player.headingscout = 2
                        except:
                            player.headingscout = 0
                        player.heading = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.headingmax = 1
                        else:
                            player.headingmax = 0

                        player_skill = player_skills[6]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.keepingscout = 1
                            else:
                                player.keepingscout = 2
                        except:
                            player.keepingscout = 0
                        player.keeping = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.keepingmax = 1
                        else:
                            player.keepingmax = 0

                        player_skill = player_skills[7]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.controlscout = 1
                            else:
                                player.controlscout = 2
                        except:
                            player.controlscout = 0
                        player.control = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.controlmax = 1
                        else:
                            player.controlmax = 0

                        player_skill = player_skills[8]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.tacklingscout = 1
                            else:
                                player.tacklingscout = 2
                        except:
                            player.tacklingscout = 0
                        player.tackling = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.tacklingmax = 1
                        else:
                            player.tacklingmax = 0

                        player_skill = player_skills[9]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.aerialscout = 1
                            else:
                                player.aerialscout = 2
                        except:
                            player.aerialscout = 0
                        player.aerial = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.aerialmax = 1
                        else:
                            player.aerialmax = 0

                        player_skill = player_skills[10]
                        try:
                            skill_sup = int(player_skill.find(class_="sup").text)
                            if skill_sup == 1:
                                player.playsscout = 1
                            else:
                                player.playsscout = 2
                        except:
                            player.playsscout = 0
                        player.plays = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        if player_skill.find(class_="maxed"):
                            player.playsmax = 1
                        else:
                            player.playsmax = 0

                        player_skill = player_skills[11]
                        player.experience = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        player_skill = player_skills[12]
                        player.form = int(
                            only_numerics(player_skill.text.split("(")[1])
                        )

                        strongs = float_right[0].find_all("strong")
                        if add_player:
                            session.add(player)

                        add_transfer = False
                        transfer = (
                            session.query(Transfers)
                            .filter(
                                Transfers.playerid == player.id, Transfers.active == 1
                            )
                            .first()
                        )
                        if not transfer:
                            transfer = Transfers()
                            add_transfer = True
                        transfer.playerid = player.id
                        transfer.deadline = date_input(
                            strongs[1].text, 0, time_zone
                        )
                        transfer.askingprice = int(only_numerics(strongs[2].text))
                        strongs = float_right[1].find_all("strong")
                        transfer.actualprice = int(only_numerics(strongs[0].text))
                        if transfer.actualprice < transfer.askingprice:
                            transfer.actualprice = transfer.askingprice
                        transfer.active = 1
                        if add_transfer:
                            session.add(transfer)
                        count_transfer += 1
                        players.append(player.id)
                        reuse_players.append(player)
                        session.commit()
                        del transfer
                        del player

                    except Exception as e:
                        logger.error(e)

            logger.info(
                f"Basic player data processed. Added: {added_players}, Modified: {modified_players}, Total: {added_players + modified_players}"
            )

            logger.info("End basic player data")

    run_sync(_async_transfers())


def job_teams():

    return


def job_bid(userid):

    session = get_db()

    user = session.query(Users).filter_by(id=userid).first()
    if not user:
        return

    utc_int = utc_input()
    bids = (
        session.query(Bids)
        .filter(Bids.userid == userid, Bids.dtstart < utc_int, Bids.active == 1)
        .all()
    )

    if bids:

        async def _async_bid():
            nonlocal bids
            async with MZDriver(headless=True) as sb:
                try:
                    await sb.open("https://www.managerzone.com/")
                    await sb.click(
                        'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
                    )
                    await sb.type('input[id="login_username"]', user.mzuser)
                    await sb.type('input[id="login_password"]', user.mzpass)
                    await sb.click('a[id="login"]')
                    await sb.wait_for_element(
                        '//*[@id="header-stats-wrapper"]/h5[3]'
                    )
                except Exception as e:
                    logger.error("Error logging in user: " + str(userid))
                    logger.error(e)
                    return

                while bids:

                    for bid in bids:
                        transfer = (
                            session.query(Transfers)
                            .filter_by(id=bid.transferid, active=1)
                            .first()
                        )
                        try:
                            await sb.open(
                                f"https://www.managerzone.com/?p=transfer&sub=players&u={transfer.playerid}"
                            )
                            await sb.wait_for_element('//*[@id="thePlayers_0"]')
                            await sb.click(
                                '//*[@id="thePlayers_0"]/div/div/div[2]/div/div[2]/table/tbody/tr/td[2]/span[1]/a'
                            )
                            bid_text = await sb.get_text(
                                '//*[@id="lightboxContent_transfer_buy_form"]/div/table/tbody/tr[2]/td/table/tbody/tr/td/table/tbody/tr/td/div/div/dl/dd[4]/span[2]'
                            )
                            next_bid = math.ceil(
                                int(
                                    only_numerics(
                                        bid_text.split("R$")[0]
                                    )
                                )
                                * 1.05
                            )
                        except Exception as e:
                            try:
                                await sb.wait_for_element(
                                    '//*[@id="players_container"]/div/p'
                                )
                                container_text = await sb.get_text(
                                    '//*[@id="players_container"]/div/p'
                                )
                                if container_text == "Waiting for playerlist":
                                    transfer.active = 0
                                    bid.active = 0
                                    session.commit()
                            except:
                                continue
                            continue

                        if next_bid <= bid.maxbid:
                            try:
                                await sb.wait_for_element(
                                    '//*[@id="transfer_place_bid_button"]'
                                )
                                await sb.execute_script(
                                    "window.confirm = function() { return true; }"
                                )
                                await sb.click(
                                    '//*[@id="transfer_place_bid_button"]'
                                )
                            except:
                                continue

                        try:
                            await sb.open(
                                f"https://www.managerzone.com/?p=transfer&sub=players&u={transfer.playerid}"
                            )
                            latest_bid_text = await sb.get_text(
                                '//*[@id="thePlayers_0"]/div/div/div[2]/div/div[2]/table/tbody/tr/td[1]/table/tbody/tr[1]/td[2]/strong'
                            )
                            latest_bid = int(only_numerics(latest_bid_text))
                            transfer.actualprice = latest_bid
                            bid.finalvalue = latest_bid
                            deadline_str = await sb.get_text(
                                '//*[@id="thePlayers_0"]/div/div/div[2]/div/div[1]/table/tbody/tr[3]/td[2]/strong'
                            )
                            transfer.deadline = date_input(date=deadline_str)
                            session.commit()
                        except Exception as e:
                            logger.error(
                                "Error updating bid and transfer info for user: "
                                + str(userid)
                                + " transferid: "
                                + str(transfer.id)
                            )
                            logger.error(e)
                            continue

                    await asyncio.sleep(random.randint(45, 60))
                    utc_int = utc_input()
                    bids = (
                        session.query(Bids)
                        .filter(Bids.dtstart < utc_int, Bids.active == 1)
                        .all()
                    )

        run_sync(_async_bid())


def job_friendlies(userid):

    session = get_db()

    user = session.query(Users).filter_by(id=userid).first()
    if not user:
        return

    if user.countryid == 0:
        logger.info(f"Skipping user {user.mzuser} with countryid 0")
        return

    logger.info(f"Friendly user: {user.mzuser}")

    weekday = datetime.now().weekday()

    if weekday == 0:
        home_tactic = user.hometue
        away_tactic = user.awaytue
    elif weekday == 1:
        home_tactic = None
        away_tactic = None
    elif weekday == 2:
        home_tactic = user.homethu
        away_tactic = user.awaythu
    elif weekday == 3:
        home_tactic = user.homefri
        away_tactic = user.awayfri
    elif weekday == 4:
        home_tactic = user.homesat
        away_tactic = user.awaysat
    elif weekday == 5:
        home_tactic = None
        away_tactic = None
    elif weekday == 6:
        home_tactic = user.homemon
        away_tactic = user.awaymon

    if home_tactic == "#":
        home_tactic = None
    if away_tactic == "#":
        away_tactic = None

    if home_tactic is None or away_tactic is None:
        logger.info(
            f"No tatctics defined for user {user.mzuser}. Skipping friendly."
        )
        return

    logger.info(f"Home tactic: {home_tactic}, Away tactic: {away_tactic}")

    async def _async_friendlies():
        async with MZDriver(headless=True) as sb:
            try:

                logger.info("Login to ManagerZone")
                await sb.open("https://www.managerzone.com/")
                await sb.click(
                    'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
                )
                await sb.type('input[id="login_username"]', user.mzuser)
                await sb.type('input[id="login_password"]', user.mzpass)
                await sb.click('a[id="login"]')
                await sb.open("https://www.managerzone.com/?p=challenges&tab=quick")
                await sb.wait_for_element_visible(
                    '//*[@id="qc-countdown-wrapper"]', timeout=10
                )
                await sb.select_option_by_value("#tactic_home", home_tactic)
                await sb.select_option_by_value("#tactic_away", away_tactic)
                await sb.click('a[id="qc-opt-in"]')

            except Exception as e:
                logger.error(
                    f"An error occurred for user {user.mzuser}: {str(e)}"
                )

    run_sync(_async_friendlies())

    logger.info(f"Finishing friendly script for user {user.mzuser}")


def job_event(userid):

    session = get_db()

    control = session.query(Mzcontrol).first()

    if control:
        if control.eventend < utc_input():
            return

    user = session.query(Users).filter_by(id=userid).first()
    if not user:
        return

    if user.countryid == 0:
        return

    int_utc_now = int(
        datetime.now().astimezone(ZoneInfo("UTC")).strftime("%Y%m%d%H%M")
    )
    if user.nextclaim > int_utc_now:
        return

    logger.info(f"Processing event user: {user.mzuser}")

    async def _async_event():
        async with MZDriver(headless=True) as sb:
            try:

                logger.info("Login to ManagerZone")
                await sb.open("https://www.managerzone.com/")
                await sb.click(
                    'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
                )
                await sb.type('input[id="login_username"]', user.mzuser)
                await sb.type('input[id="login_password"]', user.mzpass)
                await sb.click('a[id="login"]')
                await sb.open("https://www.managerzone.com/?p=event")
                await sb.wait_for_element_visible('//*[@id="claim"]', timeout=30)
                await sb.click('a[id="claim"]')
                await sb.open("https://www.managerzone.com/?p=event")
                await sb.wait_for_element_visible(
                    '//*[@id="next-reset-clock"]', timeout=30
                )
                clock_string = await sb.get_text('//*[@id="next-reset-clock"]')
                clock_parts = clock_string.split(" ")
                hours = int(only_numerics(clock_parts[0]))
                minutes = int(only_numerics(clock_parts[1])) + 1

                next_claim_date = datetime.now().astimezone(
                    ZoneInfo("UTC")
                ) + timedelta(hours=hours, minutes=minutes)

                user.nextclaim = int(next_claim_date.strftime("%Y%m%d%H%M"))
                session.commit()

                logger.info(
                    f"Claim event for user {user.mzuser} scheduled for {next_claim_date}"
                )

            except Exception as e:
                logger.error(
                    f"An error occurred for for claim event for user {user.mzuser}: {str(e)}"
                )

    run_sync(_async_event())

    logger.info("Finishing the event script")


def job_team(userid):

    session = get_db()

    user = session.query(Users).filter_by(id=userid).first()
    if not user or user.countryid == 0:
        return

    async def _async_team():
        async with MZDriver(headless=True) as sb:
            try:
                await sb.open("https://www.managerzone.com/")
                await sb.click(
                    'button[id="CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll"]'
                )
                await sb.type('input[id="login_username"]', user.mzuser)
                await sb.type('input[id="login_password"]', user.mzpass)
                await sb.click('a[id="login"]')
                await sb.wait_for_element(
                    '//*[@id="header-stats-wrapper"]/h5[3]'
                )
            except Exception as e:
                logger.error("Error logging in user: " + str(userid))
                logger.error(e)
                return

            try:
                await sb.open("https://www.managerzone.com/?p=players")
                await sb.wait_for_element('//*[@id="thePlayers_0"]', timeout=10)
                players_container = await sb.get_element("#players_container")
                outer_html = (
                    players_container.get_attribute("outerHTML")
                    if players_container
                    else ""
                )
                soup = BeautifulSoup(outer_html, "lxml")
                players_soup = soup.find_all(class_="playerContainer")
                countries = countries_data(index=1)
            except Exception as e:
                logger.error("Error loading team page for user: " + str(userid))
                logger.error(e)
                return

            players_team = (
                session.query(Players).filter_by(teamid=user.mzteamid).all()
            )
            for player in players_team:
                player.teamid = 0
            session.commit()

            for player_soup in players_soup:
                try:
                    header = player_soup.h2
                    player_id = int(header.find(class_="player_id_span").text)
                    player_data = (
                        session.query(Players).filter_by(id=player_id).first()
                    )
                    player_info = (
                        player_soup.div.div.div.table.tbody.find_all("tr")
                    )
                    if not player_data:
                        player_data = Players()
                        player_data.id = player_id
                        player_data.name = header.find(class_="player_name").text
                        player_data.national = 0
                        string_foot = player_info[0].find_all("strong")[1].text
                        if string_foot == "Left":
                            player_data.foot = 0
                        elif string_foot == "Right":
                            player_data.foot = 1
                        else:
                            player_data.foot = 2
                        add_player = True
                    else:
                        add_player = False
                    player_data.retiring = 0
                    player_data.number = int(only_numerics(header.a.text))
                    player_data.teamid = user.mzteamid
                    player_data.age = int(only_numerics(player_info[0].text))
                    player_data.transferage = player_data.age
                    player_body = player_info[1].find_all("strong")
                    player_data.height = int(only_numerics(player_body[0].text))
                    player_data.weight = int(only_numerics(player_body[1].text))
                    player_data.season = int(
                        only_numerics(player_info[2].td.strong.text)
                    )
                    player_data.country = countries[
                        player_info[3].td.span.text
                    ].id
                    if (
                        "Work" in player_info[4].text
                        or "Residency" in player_info[4].text
                    ):
                        player_data.value = int(
                            only_numerics(player_info[5].td.span.text)
                        )
                        player_data.salary = int(
                            only_numerics(player_info[6].td.span.text)
                        )
                        player_data.totalskill = int(
                            only_numerics(
                                player_info[7].find(class_="bold").text
                            )
                        )
                    else:
                        player_data.value = int(
                            only_numerics(player_info[4].td.span.text)
                        )
                        if player_data.age < 19:
                            player_data.salary = 5700
                        else:
                            player_data.salary = int(
                                only_numerics(player_info[5].td.span.text)
                            )
                        player_data.totalskill = int(
                            only_numerics(
                                player_info[6].find(class_="bold").text
                            )
                        )
                    player_info = player_soup.div.div.find(
                        class_="player_skills player_skills_responsive"
                    )
                    player_info = (
                        player_info.find_all("tbody")[0].find_all("tr")
                    )
                    player_data.speed = int(only_numerics(player_info[0].text))
                    player_data.stamina = int(only_numerics(player_info[1].text))
                    player_data.intelligence = int(
                        only_numerics(player_info[2].text)
                    )
                    player_data.passing = int(only_numerics(player_info[3].text))
                    player_data.shooting = int(only_numerics(player_info[4].text))
                    player_data.heading = int(only_numerics(player_info[5].text))
                    player_data.keeping = int(only_numerics(player_info[6].text))
                    player_data.control = int(only_numerics(player_info[7].text))
                    player_data.tackling = int(only_numerics(player_info[8].text))
                    player_data.aerial = int(only_numerics(player_info[9].text))
                    player_data.plays = int(only_numerics(player_info[10].text))
                    player_data.experience = int(
                        only_numerics(player_info[11].text)
                    )
                    player_data.form = int(only_numerics(player_info[12].text))

                    if player_info[0].find(class_="maxed"):
                        player_data.speedmax = 1
                    else:
                        player_data.speedmax = 0

                    if player_info[1].find(class_="maxed"):
                        player_data.staminamax = 1
                    else:
                        player_data.staminamax = 0

                    if player_info[2].find(class_="maxed"):
                        player_data.intelligencemax = 1
                    else:
                        player_data.intelligencemax = 0

                    if player_info[3].find(class_="maxed"):
                        player_data.passingmax = 1
                    else:
                        player_data.passingmax = 0

                    if player_info[4].find(class_="maxed"):
                        player_data.shootingmax = 1
                    else:
                        player_data.shootingmax = 0

                    if player_info[5].find(class_="maxed"):
                        player_data.headingmax = 1
                    else:
                        player_data.headingmax = 0

                    if player_info[6].find(class_="maxed"):
                        player_data.keepingmax = 1
                    else:
                        player_data.keepingmax = 0

                    if player_info[7].find(class_="maxed"):
                        player_data.controlmax = 1
                    else:
                        player_data.controlmax = 0

                    if player_info[8].find(class_="maxed"):
                        player_data.tacklingmax = 1
                    else:
                        player_data.tacklingmax = 0

                    if player_info[9].find(class_="maxed"):
                        player_data.aerialmax = 1
                    else:
                        player_data.aerialmax = 0

                    if player_info[10].find(class_="maxed"):
                        player_data.playsmax = 1
                    else:
                        player_data.playsmax = 0

                    player_data.traininginfo = 1

                    if add_player:

                        link = (
                            "https://www.managerzone.com/ajax.php?p=players&sub=scout_report&sport=soccer&pid="
                            + str(player_data.id)
                        )
                        await sb.open(link)

                        scout_report_el = await sb.get_element("/html/body")
                        body_html = (
                            scout_report_el.get_attribute("outerHTML")
                            if scout_report_el
                            else ""
                        )
                        scout_report = BeautifulSoup(body_html, "lxml")
                        scout_report = scout_report.find_all("dd")

                        player_data.starhigh = 0
                        player_data.starlow = 0
                        player_data.startraining = 0
                        player_data.speedscout = 0
                        player_data.staminascout = 0
                        player_data.intelligencescout = 0
                        player_data.passingscout = 0
                        player_data.shootingscout = 0
                        player_data.headingscout = 0
                        player_data.keepingscout = 0
                        player_data.controlscout = 0
                        player_data.tacklingscout = 0
                        player_data.aerialscout = 0
                        player_data.playsscout = 0
                        player_data.scoutinfo = 0

                        if len(scout_report) > 0:

                            player_data.scoutinfo = 1

                            player_data.starhigh = len(
                                scout_report[0].find_all(
                                    class_="fa fa-star fa-2x lit"
                                )
                            )
                            player_data.starlow = len(
                                scout_report[1].find_all(
                                    class_="fa fa-star fa-2x lit"
                                )
                            )
                            player_data.startraining = len(
                                scout_report[2].find_all(
                                    class_="fa fa-star fa-2x lit"
                                )
                            )

                            high_names = scout_report[0].find_all(
                                class_="blurred"
                            )
                            low_names = scout_report[1].find_all(
                                class_="blurred"
                            )
                            high_skill = [
                                high_names[0].text,
                                high_names[1].text,
                            ]
                            low_skill = [low_names[0].text, low_names[1].text]

                            if "Speed" in high_skill:
                                player_data.speedscout = 1
                            if "Stamina" in high_skill:
                                player_data.staminascout = 1
                            if "Play Intelligence" in high_skill:
                                player_data.intelligencescout = 1
                            if "Passing" in high_skill:
                                player_data.passingscout = 1
                            if "Shooting" in high_skill:
                                player_data.shootingscout = 1
                            if "Heading" in high_skill:
                                player_data.headingscout = 1
                            if "Keeping" in high_skill:
                                player_data.keepingscout = 1
                            if "Ball Control" in high_skill:
                                player_data.controlscout = 1
                            if "Tackling" in high_skill:
                                player_data.tacklingscout = 1
                            if "Aerial Passing" in high_skill:
                                player_data.aerialscout = 1
                            if "Set Plays" in high_skill:
                                player_data.playsscout = 1
                            if "Speed" in low_skill:
                                player_data.speedscout = 2
                            if "Stamina" in low_skill:
                                player_data.staminascout = 2
                            if "Play Intelligence" in low_skill:
                                player_data.intelligencescout = 2
                            if "Passing" in low_skill:
                                player_data.passingscout = 2
                            if "Shooting" in low_skill:
                                player_data.shootingscout = 2
                            if "Heading" in low_skill:
                                player_data.headingscout = 2
                            if "Keeping" in low_skill:
                                player_data.keepingscout = 2
                            if "Ball Control" in low_skill:
                                player_data.controlscout = 2
                            if "Tackling" in low_skill:
                                player_data.tacklingscout = 2
                            if "Aerial Passing" in low_skill:
                                player_data.aerialscout = 2
                            if "Set Plays" in low_skill:
                                player_data.playsscout = 2

                        session.add(player_data)

                    player_data.changedat = utc_input()
                    session.commit()

                except Exception as e:
                    logger.error(
                        "Error parsing player info for user: " + str(userid)
                    )
                    logger.error(e)
                    continue

    run_sync(_async_team())

    return
