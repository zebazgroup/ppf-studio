const $ = s => document.querySelector(s)
const lang = document.documentElement.lang
const t = s => s.split('|')[['en','ckb','ar'].indexOf(lang)]
function append(parent, tag, text){
  const node=document.createElement(tag)
  node.textContent=text
  parent.append(node)
  return node
}
document.addEventListener('click', e=>{
  if(!e.target.closest('.language')) $('.language').open=false
})
document.querySelectorAll('[data-confirm]').forEach(form=>{
  form.onsubmit=()=>confirm(form.dataset.confirm)
})
if($('#search')) $('#search').oninput=e=>{
  document.querySelectorAll('[data-search]').forEach(row=>{
    row.hidden=!row.dataset.search.toLowerCase().includes(e.target.value.trim().toLowerCase())
  })
}
if($('#lookup')){
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  function typeText(node){
    if(reduced.matches || !window.Intl?.Segmenter) return
    const full = node.textContent
    const characters = Array.from(new Intl.Segmenter(lang).segment(full), part=>part.segment)
    // Keep the complete text in flow for line wrapping and screen readers.
    const original = document.createElement('span')
    original.append(...node.childNodes)
    original.className = 'typed-original'
    node.append(original)
    const overlay = append(node,'span','')
    overlay.className = 'typed-copy'
    overlay.setAttribute('aria-hidden','true')
    const start = performance.now()
    const interval = Math.min(52, 1100 / characters.length)
    function frame(now){
      const count = 1 + Math.floor(Math.max(0,now-start) / interval)
      if(reduced.matches || count >= characters.length){
        overlay.remove()
        original.replaceWith(...original.childNodes)
        return
      }
      overlay.textContent = characters.slice(0,count).join('')
      requestAnimationFrame(frame)
    }
    frame(start)
  }
  const observer = new IntersectionObserver(entries=>{
    for(const {target,isIntersecting} of entries){
      if(!isIntersecting) continue
      observer.unobserve(target)
      if(target.matches('section')) target.classList.add('visible')
      else typeText(target)
    }
  }, {rootMargin:'0px 0px -32px'})
  document.querySelectorAll('section, section h2, #faq summary, #faq p').forEach(node=>observer.observe(node))
  document.querySelectorAll('.slides button').forEach(button=>button.onclick=()=>{
    const next=$('.studio').classList.toggle('second')
    $('progress').value=next?2:1
    $('.slides strong').textContent=next?'02':'01'
  })
  const failed=t('Unable to load. Try again later.|بارکردن سەرکەوتوو نەبوو. دواتر هەوڵ بدەوە.|تعذر التحميل. حاول لاحقاً.')
  fetch('/api/gallery').then(r=>r.json()).then(rows=>{
    for(const row of rows){
      const card=append($('#cars'),'article','')
      if(row.has_photo){
        const slots = row.photo_slots || [1]
        const img=append(card,'img','')
        img.className='fit-vehicle-photo'
        img.alt=row.model
        img.loading='lazy'
        const photoUrl = slot => `/photo/${row.photo_id}${slot === 1 ? '' : `/${slot}`}`
        img.src=photoUrl(slots[0])
        if(slots.length > 1){
          const picker = append(card,'div','')
          picker.className = 'vehicle-photo-picker'
          picker.setAttribute('role','group')
          picker.setAttribute('aria-label',t('Vehicle photos|وێنەکانی ئۆتۆمبێل|صور السيارة'))
          const buttons = slots.map((slot, index) => {
            const button = append(picker,'button',String(index + 1))
            button.type = 'button'
            button.setAttribute('aria-label',`${t('Photo|وێنە|الصورة')} ${index + 1}`)
            button.setAttribute('aria-pressed',String(index === 0))
            button.onclick=()=>{
              img.src=photoUrl(slot)
              for(const choice of buttons) choice.setAttribute('aria-pressed',String(choice === button))
            }
            return button
          })
        }
      }
      append(card,'h3',row.model)
      append(card,'bdi','VIN •••• '+row.last4)
    }
  }).catch(()=>$('#cars').textContent=failed)
  const dialog=$('#result')
  $('dialog button').onclick=()=>dialog.close()
  const show=message=>{
    $('dialog h2').textContent=message
    dialog.showModal()
  }
  $('#lookup').onsubmit=async e=>{
    e.preventDefault()
    $('dl').replaceChildren()
    const vin=$('#vin').value.trim().toUpperCase()
    if(!/^[A-HJ-NPR-Z0-9]{17}$/.test(vin))return show(t('Enter 17 letters or digits, excluding I, O and Q.|١٧ پیت یان ژمارە بنووسە بەبێ I و O و Q.|أدخل 17 حرفاً أو رقماً باستثناء I وO وQ.'))
    $('#lookup button').disabled=true
    try{
      const r=await fetch('/api/verify?lang='+encodeURIComponent(lang),{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({vin})})
      if(r.status===404)return show(t('No warranty found|گەرەنتی نەدۆزرایەوە|لم يتم العثور على ضمان'))
      if(r.status===429)return show(t('Try again in five minutes|دوای پێنج خولەک هەوڵ بدەوە|حاول بعد خمس دقائق'))
      if(!r.ok)throw Error()
      const v=await r.json()
      const labels = {
        model:'Vehicle|ئۆتۆمبێل|السيارة', model_year:'Model year|ساڵی مۆدێل|سنة الموديل',
        paint_color:'Paint color|ڕەنگی ئۆتۆمبێل|لون السيارة', film:'PPF film|جۆری فیلمی PPF|نوع فيلم PPF',
        coverage:'Coverage|داپۆشین|التغطية', warranty_term:'Warranty term|ماوەی گەرەنتی|مدة الضمان',
        installed:'Installed|دامەزراندن|التركيب', expires:'Expires|کۆتایی|الانتهاء'
      }
      for(const [key,label] of Object.entries(labels)){
        if (!v[key]) continue
        append($('dl'),'dt',t(label))
        append($('dl'),'dd',v[key]).dir='auto'
      }
      show(v.active?t('Active warranty|گەرەنتی چالاکە|الضمان سارٍ'):t('Inactive warranty|گەرەنتی چالاک نییە|الضمان غير سارٍ'))
    }catch{show(failed)}finally{$('#lookup button').disabled=false}
  }
}

// Trace the original artwork, keeping holes and detached strokes with their letter.
async function playIntro(layer){
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const logo = $('.logo img')
  const svg = layer.querySelector('svg')
  const events = new AbortController()
  function finish(){
    events.abort()
    layer.remove()
    logo.classList.add('landed')
  }
  if(reduced.matches) return finish()
  layer.classList.add("running")
  const timeout = setTimeout(finish,3400)
  for(const event of ['pointerdown','keydown','wheel']){
    window.addEventListener(event,finish,{once:true,passive:true,signal:events.signal})
  }
  try{
    const response = await fetch(logo.src,{signal:events.signal})
    const source = new DOMParser().parseFromString(await response.text(),'image/svg+xml')
    const contours = source.querySelector('path').getAttribute('d').match(/M[^Z]+Z/g)
    const groups = [[8,9,10],[0,1,6],[3,4,5],[7],[2]]
    const drawings = groups.map((indexes,i)=>{
      const path = document.createElementNS(svg.namespaceURI,'path')
      path.setAttribute('d',indexes.map(index=>contours[index]).join(' '))
      path.setAttribute('pathLength','1')
      path.setAttribute('stroke-dasharray','1')
      svg.append(path)
      return path.animate([
        {strokeDashoffset:'1',opacity:0},
        {strokeDashoffset:'.92',opacity:1,offset:.12},
        {strokeDashoffset:'0',fill:'transparent',stroke:'#ff4945',offset:.73},
        {strokeDashoffset:'0',fill:'#fff',stroke:'transparent'}
      ],{duration:930,delay:i*210,fill:'both',easing:'ease-in-out'}).finished
    })
    await Promise.all(drawings)
    if(!layer.isConnected) return
    const rect = svg.getBoundingClientRect()
    const dest = logo.getBoundingClientRect()
    if(dest.bottom <= 0){
      await layer.animate([{opacity:1},{opacity:0}],{delay:170,duration:500,fill:'forwards'}).finished
      return
    }
    const x = dest.x + dest.width/2 - rect.x - rect.width/2
    const y = dest.y + dest.height/2 - rect.y - rect.height/2
    const timing = {delay:170,duration:680,easing:'cubic-bezier(.72,0,.2,1)',fill:'forwards'}
    layer.animate([{backgroundColor:'#060709'},{backgroundColor:'transparent'}],timing)
    await svg.animate([{transform:'none'},{transform:`translate(${x}px,${y}px) scale(${dest.width/rect.width})`,filter:'none'}],timing).finished
  }catch{
    // A skipped intro or unavailable SVG must never block the page.
  }finally{
    clearTimeout(timeout)
    finish()
  }
}
if($('#intro')) playIntro($('#intro'))

function setupProtection(){
  const reduced = matchMedia('(prefers-reduced-motion: reduce)')
  const stage = $('.film-stage')
  const sheet = $('#sheet'), seal = $('#seal'), glint = $('#glint')
  const guard = $('#guard'), check = $('#checkmark')
  const clamp = value => Math.min(1,Math.max(0,value))
  const ease = value => (1-Math.cos(Math.PI*clamp(value)))/2
  let frame, played = false
  function render(ms){
    // The far edge settles first. The free edge bends as it meets the hood.
    const back = 128*(1-ease(ms/2200))
    const front = back + 10*(1-ease(ms/2200))
    const curl = 9*Math.sin(Math.PI*clamp(ms/2200))
    sheet.setAttribute('d',`M176 ${269-front} Q184 ${251-front-curl} 227 ${244-back} L275 ${230-back} Q300 ${225-back+curl} 548 ${227-back} L566 ${246-back} L360 ${271-front} Q260 ${271-front+curl} 176 ${269-front}Z`)
    sheet.style.opacity = 1-ease((ms-2180)/450)
    seal.setAttribute('width', 820*ease((ms-1450)/1960))
    seal.style.opacity = 1-.8*ease((ms-3400)/1000)
    glint.setAttribute('x', 1030*ease((ms-2850)/1500))
    const reveal = ease((ms-3710)/540)
    guard.setAttribute('transform',`translate(626 330) scale(${.65+.35*reveal}) translate(-45 -49)`)
    guard.style.opacity = reveal
    check.setAttribute('stroke-dashoffset',1-ease((ms-4130)/610))
  }
  function play(){
    played = true
    cancelAnimationFrame(frame)
    const start = performance.now()
    function tick(now){
      render(now-start)
      if(now-start<4800) frame=requestAnimationFrame(tick)
    }
    frame=requestAnimationFrame(tick)
  }
  render(4800)
  $('#replay').onclick = play
  const observer = new IntersectionObserver(entries=>{
    for(const entry of entries){
      if(!entry.isIntersecting || entry.intersectionRatio<.35) continue
      observer.unobserve(entry.target)
      if(reduced.matches) continue
      if(entry.target===stage){
        if(!played) play()
      }else entry.target.classList.add('moving')
    }
  },{threshold:.35})
  observer.observe(stage)
  document.querySelectorAll('.shot').forEach(el=>observer.observe(el))
  new MutationObserver(()=>{
    document.querySelectorAll('#cars img:not(.moving)').forEach(el=>observer.observe(el))
  }).observe($('#cars'),{childList:true})
}
if($('#protection')) setupProtection()

document.querySelectorAll('.pdf-tools').forEach(form=>{
  const share=form.querySelector('[data-share]')
  const hint=form.querySelector('[role=status]')
  if(!navigator.share || !navigator.canShare){
    hint.hidden=false
    return
  }
  share.hidden=false
  share.onclick=async()=>{
    share.disabled=true
    try{
      const response=await fetch(form.action,{method:'POST',body:new FormData(form)})
      if(!response.ok || !response.headers.get('content-type')?.startsWith('application/pdf')) throw Error()
      const file=new File([await response.blob()],'ZEBAZ-Warranty.pdf',{type:'application/pdf'})
      if(!navigator.canShare({files:[file]})) throw Error()
      await navigator.share({files:[file],title:'ZEBAZ PPF'})
    }catch(error){
      if(error.name!=='AbortError') hint.hidden=false
    }finally{
      share.disabled=false
    }
  }
})
document.querySelectorAll('.send-options input').forEach(box=>{
  box.onchange=()=>{box.form.elements[box.name.slice(5)].required=box.checked}
})

function setupVinSpecs(form) {
  const vinInput = form.elements.vin
  const modelInput = form.elements.model
  const snapshot = form.elements.vin_snapshot
  const panel = form.querySelector('.vin-specs')
  const status = panel.querySelector('[role=status]')
  const retry = panel.querySelector('[data-vin-retry]')
  const details = panel.querySelector('details')
  const specs = details.querySelector('dl')
  const vpicSource = details.querySelector('[data-vpic-source]')
  const messages = {
    loading: t('Looking up vehicle specifications…|تایبەتمەندییەکانی ئۆتۆمبێل دەدۆزرێنەوە…|جارٍ البحث عن مواصفات السيارة…'),
    matched: t('Vehicle specifications found. Check the make and model before saving.|زانیارییەکانی ئۆتۆمبێل دۆزرانەوە. پێش پاشەکەوتکردن مارکە و مۆدێل بپشکنە.|تم العثور على المواصفات. راجع الشركة والطراز قبل الحفظ.'),
    catalog_match: t('Specifications found by VIN prefix in the parts catalog. Confirm the model before saving.|بە پێی سەرەتای VIN زانیاری لە کاتەلۆگی پارچەکان دۆزرایەوە. پێش پاشەکەوتکردن مۆدێل پشتڕاست بکەرەوە.|تم العثور على مواصفات في كتالوج القطع حسب بداية رقم الهيكل. تأكد من الطراز قبل الحفظ.'),
    partial: t('Only some specifications were found. Enter the make and model manually.|هەندێک زانیاری دۆزرایەوە. مارکە و مۆدێل بە دەست بنووسە.|توفرت بعض المواصفات فقط. أدخل الشركة والطراز يدويًا.'),
    not_found: t('No specifications found. Enter the make and model manually.|زانیاری نەدۆزرایەوە. مارکە و مۆدێل بە دەست بنووسە.|لم يتم العثور على مواصفات. أدخل الشركة والطراز يدويًا.'),
    unavailable: t('Lookup is unavailable. Try again or enter the make and model manually.|گەڕان بەردەست نییە. دووبارە هەوڵ بدەوە یان مارکە و مۆدێل بە دەست بنووسە.|البحث غير متاح. أعد المحاولة أو أدخل الشركة والطراز يدويًا.'),
    rate_limited: t('Too many lookups. Try again in five minutes or enter the details manually.|گەڕان زۆرە. دوای پێنج خولەک هەوڵ بدەوە یان زانیارییەکان بە دەست بنووسە.|طلبات بحث كثيرة. حاول بعد خمس دقائق أو أدخل التفاصيل يدويًا.')
  }
  const readVin = () => vinInput.value.trim().toUpperCase()
  let lastVin, autoModel, pending

  async function lookup(force = false) {
    const vin = readVin()
    if (!force && vin === lastVin) return
    lastVin = vin
    pending?.abort()
    snapshot.value = ''
    if (autoModel && modelInput.value === autoModel) modelInput.value = ''
    autoModel = undefined
    status.textContent = ''
    specs.replaceChildren()
    details.hidden = true
    details.open = false
    retry.hidden = true
    panel.hidden = !/^[A-HJ-NPR-Z0-9]{17}$/.test(vin)
    if (panel.hidden) return

    const current = new AbortController()
    pending = current
    status.textContent = messages.loading
    try {
      const response = await fetch(form.dataset.vinLookup, {
        method: 'POST',
        body: new URLSearchParams({vin, csrf: form.elements.csrf.value}),
        signal: current.signal
      })
      if (current.signal.aborted || readVin() !== vin) return
      if (response.status === 429) {
        status.textContent = messages.rate_limited
        retry.hidden = false
        return
      }
      if (!response.ok) throw Error()
      const result = await response.json()
      if (current.signal.aborted || readVin() !== vin) return
      snapshot.value = result.snapshot || ''
      if (result.model && !modelInput.value.trim() && result.model.length <= modelInput.maxLength) {
        modelInput.value = autoModel = result.model
      }
      for (const {label, value} of result.specifications) {
        append(specs,'dt',label).dir = 'auto'
        append(specs,'dd',value).dir = 'auto'
      }
      details.hidden = !specs.childElementCount
      details.open = !details.hidden
      vpicSource.hidden = result.status === 'catalog_match'
      status.textContent = messages[result.status]
    } catch {
      if (current.signal.aborted || readVin() !== vin) return
      status.textContent = messages.unavailable
      retry.hidden = false
    }
  }

  modelInput.addEventListener('input', () => { autoModel = undefined })
  vinInput.addEventListener('input', () => lookup())
  retry.addEventListener('click', () => lookup(true))
  window.addEventListener('pageshow', () => lookup())
  lookup()
}

document.querySelectorAll('[data-vin-lookup]').forEach(setupVinSpecs)

document.querySelectorAll('.vehicle-photo-slot').forEach(slot => {
  const input = slot.querySelector('input')
  const preview = slot.querySelector('img')
  const original = preview.getAttribute('src')
  const maxBytes = Number(slot.closest('.vehicle-photos').dataset.maxBytes)
  let objectUrl
  input.addEventListener('change', () => {
    if(objectUrl) URL.revokeObjectURL(objectUrl)
    objectUrl = undefined
    const file = input.files[0]
    const tooLarge = file && file.size > maxBytes
    input.setCustomValidity(tooLarge ? t('Use a photo up to 8 MB.|وێنەیەک تا ٨ مێگابایت هەڵبژێرە.|اختر صورة لا تتجاوز ٨ ميغابايت.') : '')
    if(file && !tooLarge) objectUrl = URL.createObjectURL(file)
    const source = objectUrl || original
    preview.hidden = !source
    if(source) preview.src = source
    else preview.removeAttribute('src')
    if(tooLarge) input.reportValidity()
  })
})

document.querySelectorAll('[data-warranty-form]').forEach(form => {
  const {coverage, installed, expires} = form.elements
  function updateExpiry() {
    const months = Number(coverage.selectedOptions[0]?.dataset.months || 0)
    const date = installed.valueAsDate
    expires.readOnly = Boolean(months)
    if (!months) return
    if (!date) { expires.value = ''; return }
    const day = date.getUTCDate()
    date.setUTCDate(1)
    date.setUTCMonth(date.getUTCMonth() + months)
    const month = date.getUTCMonth()
    date.setUTCDate(day)
    if (date.getUTCMonth() !== month) date.setUTCDate(0)
    expires.valueAsDate = date.getUTCFullYear() <= 9999 ? date : null
  }
  updateExpiry()
  installed.addEventListener('change', updateExpiry)
  coverage.addEventListener('change', updateExpiry)
})
